"""Twilio WhatsApp sandbox adapter, behind the same conversation service as the web chat. Off unless set up.

Twilio posts each inbound message to a webhook. We verify its signature and answer at once with an empty TwiML
document (the agent can take 8 s when the model is slow, and Twilio will not wait), and do the work after
that: handle the message, then send each reply through Twilio's REST API.

  * Signed requests only: HMAC-SHA1 of the webhook URL plus the sorted form fields, keyed by the token.
  * Duplicate deliveries (the same MessageSid) are ignored.
  * A tester's number is linked to a labelled demo case; the number is kept in the PII table only.
  * Voice notes and files get a fixed "please type" reply and are never read or sent to a model. A location
    pin is dropped (nothing of it is kept) and the customer is asked to type the address.
  * Keys come from the environment only. Logs carry case ids and exception class names, never numbers or text.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import OrderedDict
from collections.abc import Callable
from typing import Protocol

from fastapi import APIRouter, BackgroundTasks, FastAPI, HTTPException, Request, Response

from app.agent.service import ConversationNotFound, ConversationService
from app.config import Settings
from app.db import conversations as db
from app.messages.templates import render

log = logging.getLogger("ndr.whatsapp")

API = "https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
Post = Callable[[str, dict[str, str], bytes, float], tuple[int, bytes, str]]  # status, body, Retry-After
MIN_GAP = 3.0  # seconds between two messages we send
MAX_ATTEMPTS = 4
MAX_WAIT = 60.0  # the longest we wait on one 429, whatever Retry-After says
CHUNK = 1500  # Twilio refuses a body over 1600 characters


class Sender(Protocol):
    def send(self, to: str, text: str) -> None: ...


def verify_signature(token: str, url: str, params: dict[str, str], signature: str) -> bool:
    data = url + "".join(k + params[k] for k in sorted(params))
    expected = base64.b64encode(hmac.new(token.encode(), data.encode(), hashlib.sha1).digest()).decode()
    return hmac.compare_digest(expected, signature)


def _urllib_post(url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, bytes, str]:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
            return r.status, r.read(), ""
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers.get("Retry-After", "")


def _retry_after(value: str) -> float:
    try:
        return min(max(float(value), 1.0), MAX_WAIT)
    except ValueError:
        return 5.0  # no usable header: a short wait


def chunks(texts: list[str]) -> list[str]:
    """All the replies of one turn as one message; only a very long turn is split, at a reply boundary."""
    out: list[str] = []
    for t in texts:
        if out and len(out[-1]) + 2 + len(t) <= CHUNK:
            out[-1] += "\n\n" + t
        else:
            out.append(t)
    return out


def _whatsapp(number: str) -> str:
    return number if number.startswith("whatsapp:") else f"whatsapp:{number}"


class TwilioSender:
    def __init__(
        self, account_sid: str, auth_token: str, from_number: str, *, post: Post = _urllib_post,
        sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
        timeout: float = 10.0, min_gap: float = MIN_GAP, status_callback: str = "",
    ) -> None:  # fmt: skip
        self._status_callback = status_callback
        self._clock, self._gap = clock, min_gap
        self._last: float | None = None
        self._pace = threading.Lock()
        self._sid, self._from, self._post, self._sleep, self._timeout = (
            account_sid,
            from_number,
            post,
            sleep,
            timeout,
        )
        self._auth = "Basic " + base64.b64encode(f"{account_sid}:{auth_token}".encode()).decode()

    def __repr__(self) -> str:
        return "TwilioSender(<keys hidden>)"

    def send(self, to: str, text: str) -> None:
        fields = {"To": _whatsapp(to), "From": _whatsapp(self._from), "Body": text}
        if self._status_callback:
            fields["StatusCallback"] = self._status_callback  # Twilio reports failed deliveries here
        body = urllib.parse.urlencode(fields).encode()
        headers = {"Authorization": self._auth, "Content-Type": "application/x-www-form-urlencoded"}
        with self._pace:  # one sender at a time, so the gap holds across threads
            for attempt in range(1, MAX_ATTEMPTS + 1):
                self._wait_for_gap()
                retry_after = ""
                try:
                    code, _, retry_after = self._post(API.format(sid=self._sid), headers, body, self._timeout)
                except (TimeoutError, OSError):
                    code = 599
                self._last = self._clock()
                if code < 300:
                    return
                if attempt == MAX_ATTEMPTS or (400 <= code < 500 and code != 429):
                    raise SendFailed(f"twilio answered {code}")
                if code == 429:
                    self._sleep(_retry_after(retry_after))  # told to wait: wait that long, then try again
                else:
                    self._sleep(1.0)  # a 5xx or a network error

    def _wait_for_gap(self) -> None:
        if self._last is not None:
            wait = self._gap - (self._clock() - self._last)
            if wait > 0:
                self._sleep(wait)


class SendFailed(Exception):
    """Carries a status, never a number or text."""


class WhatsAppChannel:
    def __init__(
        self, service: ConversationService, conn_getter: Callable[[], object], sender: Sender
    ) -> None:
        self._service, self._sender = service, sender
        self._conn = conn_getter
        self._seen: OrderedDict[str, None] = (
            OrderedDict()
        )  # media and pin messages: no database row to dedupe on
        self._lock = threading.Lock()
        service.on_desk_reply = self.push_desk_reply
        service.on_system_message = self.push_system

    # ------------------------------------------------------------------ outbound

    def _send(self, to: str, texts: list[str], case_id: str) -> None:
        for text in chunks(texts):  # one message per turn
            try:
                self._sender.send(to, text)
            except Exception as e:  # never log the number or the text
                log.error("whatsapp send failed: %s (case %s)", type(e).__name__, case_id)
                return

    def push_system(self, case_id: str, texts: list[str]) -> None:
        phone = db.channel_phone(self._service.conn, case_id)
        if phone and not db.case_opted_out(self._service.conn, case_id):
            self._send(phone, texts, case_id)

    def push_desk_reply(self, case_id: str, text: str) -> None:
        phone = db.channel_phone(self._service.conn, case_id)
        if phone and not db.case_opted_out(
            self._service.conn, case_id
        ):  # checked again, right before sending
            self._send(phone, [text], case_id)

    def delivery_report(self, params: dict[str, str]) -> None:
        state = params.get("MessageStatus", "")
        if state not in ("failed", "undelivered"):
            return  # delivered, read and the rest are not proof of anything: only a failure matters here
        if not self._first_seen(f"{params.get('MessageSid', '')}:{state}"):
            return  # the same report again
        case_id = db.channel_case(self._service.conn, params.get("To", ""))
        if case_id is None:
            return
        now = self._service.now()
        db.audit(
            self._service.conn,
            case_id,
            str(uuid.uuid4()),
            "message",
            "delivery_failed",
            {"status": state},
            now,
        )
        if self._service.calls is not None:
            self._service.calls.on_delivery_failed(case_id, now)

    # ------------------------------------------------------------------ inbound

    def _first_seen(self, sid: str) -> bool:
        with self._lock:
            if sid in self._seen:
                return False
            self._seen[sid] = None
            while len(self._seen) > 2000:
                self._seen.popitem(last=False)
            return True

    def _new_case(self, phone: str) -> str:
        case_id, opening = self._service.create_demo_case(db.channel_count(self._service.conn))
        db.link_channel(self._service.conn, phone, case_id, self._service.now())
        self._service.set_reminders(case_id)  # a reachable channel: this case gets its one reminder
        self._send(phone, opening, case_id)
        return case_id

    def inbound(self, params: dict[str, str]) -> None:
        sid, phone = params.get("MessageSid", ""), params.get("From", "")
        if not sid or not phone.startswith("whatsapp:"):
            return
        text = (params.get("Body") or "").strip()
        case_id = db.channel_case(self._service.conn, phone)
        if case_id is None or text.lower() in ("demo", "restart"):
            if self._first_seen(sid):
                self._new_case(phone)  # a new tester, or "demo": a fresh labelled sample case
            return
        language = self._service.language_of(case_id)
        if params.get("Latitude") or params.get("Longitude"):
            if self._first_seen(sid):
                self._send(phone, [render("type_address", language)], case_id)  # the pin itself is dropped
            return
        if int(params.get("NumMedia") or 0) > 0:
            if self._first_seen(sid):
                self._send(
                    phone, [render("type_please", language)], case_id
                )  # never read, never sent to a model
            return
        if not text:
            return
        try:
            replies = self._service.handle(case_id, text, provider_message_id=f"twilio:{sid}")
        except ConversationNotFound:
            if self._first_seen(sid):
                self._new_case(phone)  # after a restart the sample conversation is gone: start another
            return
        self._send(phone, replies, case_id)


def install(app: FastAPI, settings: Settings, service: ConversationService, sender: Sender | None) -> None:
    """Mounts the webhook only when the adapter is fully configured (or a sender is injected for a test)."""
    if not settings.whatsapp_enabled:
        return
    status_url = settings.twilio_webhook_url.removesuffix("/twilio") + "/status"
    channel = WhatsAppChannel(
        service,
        lambda: service.conn,
        sender
        or TwilioSender(
            settings.twilio_account_sid,
            settings.twilio_auth_token,
            settings.twilio_whatsapp_from,
            status_callback=status_url if settings.whatsapp_status_callback else "",
        ),
    )
    router = APIRouter(prefix="/api/whatsapp")

    @router.post("/twilio")
    async def webhook(request: Request, background: BackgroundTasks) -> Response:
        raw = (await request.body()).decode("utf-8", errors="replace")  # urlencoded: no extra dependency
        params = dict(urllib.parse.parse_qsl(raw, keep_blank_values=True))
        signature = request.headers.get("X-Twilio-Signature", "")
        if not signature or not verify_signature(
            settings.twilio_auth_token, settings.twilio_webhook_url, params, signature
        ):
            raise HTTPException(403)
        background.add_task(channel.inbound, params)  # after the answer: the model can take 8 s
        return Response("<Response/>", media_type="text/xml")

    @router.post("/status")
    async def status(request: Request) -> Response:
        """Twilio's report on a message we sent. A failed or undelivered one means the customer was not
        reached in chat: the phone step may call at once instead of waiting for the reminder."""
        raw = (await request.body()).decode("utf-8", errors="replace")
        params = dict(urllib.parse.parse_qsl(raw, keep_blank_values=True))
        signature = request.headers.get("X-Twilio-Signature", "")
        if not signature or not verify_signature(settings.twilio_auth_token, status_url, params, signature):
            raise HTTPException(403)
        channel.delivery_report(params)
        return Response(status_code=204)

    app.include_router(router)
