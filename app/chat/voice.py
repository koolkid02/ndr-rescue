"""The phone as a channel, built like whatsapp.py: Twilio Voice calls the customer, and what they say or press goes
into the same turn function as a typed message.

  * The call goes out once per case (the `calls` table has one row per case at most), only to numbers on the
    allowed list, never between 21:00 and 09:00 IST, never after STOP or a handoff. Placing a call is never
    retried: a lost answer could ring the customer twice, so an error sends the case to the desk instead.
  * Twilio posts to /api/voice/answer, /gather and /status. Every request is signature-checked. A repeat of the
    same prompt's answer (same turn number) gets the same reply and does nothing twice.
  * `<Gather input="speech dtmf">`: Twilio hears the audio and sends us text. We never record, never store or
    send audio, and never log speech text or a phone number.
  * The phone speaks fixed sentences (voice_text.py): the brand and "your delivery", nothing else about the order.
  * Keys: 1 morning, 2 afternoon, 3 evening on the next day that has the slot, 0 a person, 9 stop all contact.
    A choice is read back and needs 1 to confirm. 9 is a real STOP. The booking itself goes through the same
    safe writer as in chat: this module only turns keys into the words the chat already understands.
  * The model gets 3 seconds on a call; after that the rules answer and the keys are offered again.
"""

# ruff: noqa: E501
from __future__ import annotations

import base64
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import OrderedDict
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Protocol

from fastapi import APIRouter, FastAPI, HTTPException, Request, Response

from app.agent.rules import IST, in_quiet_hours, parse_clock, slots_left_today
from app.agent.service import ConversationNotFound, ConversationService
from app.chat import voice_text as vt
from app.chat.whatsapp import verify_signature
from app.config import Settings
from app.db import calls as calls_db
from app.db import conversations as db
from app.llm.gemini import time_budget

log = logging.getLogger("ndr.voice")

CALLS_API = "https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls.json"
Post = Callable[[str, dict[str, str], bytes, float], tuple[int, bytes]]
STALE_AFTER = timedelta(minutes=15)  # a call with no result this long after the last sign of life: the desk
ACTIVE = ("pending", "queued", "in_progress")
KEY_TEXT = {"1": "morning", "2": "afternoon", "3": "evening"}


class CallPlacer(Protocol):
    def place(self, to: str, answer_url: str, status_url: str, machine_detection: bool) -> str:
        """Start one call and return Twilio's call id. Raises on any failure; never retries."""
        ...


def _urllib_post(url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


class CallFailed(Exception):
    """Carries a status, never a number."""


class TwilioCaller:
    def __init__(
        self, account_sid: str, auth_token: str, from_number: str, *, post: Post = _urllib_post, timeout: float = 15.0
    ) -> None:  # fmt: skip
        self._sid, self._from, self._post, self._timeout = account_sid, from_number, post, timeout
        self._auth = "Basic " + base64.b64encode(f"{account_sid}:{auth_token}".encode()).decode()

    def __repr__(self) -> str:
        return "TwilioCaller(<keys hidden>)"

    def place(self, to: str, answer_url: str, status_url: str, machine_detection: bool) -> str:
        fields = {
            "To": to, "From": self._from, "Url": answer_url, "StatusCallback": status_url,
            "StatusCallbackEvent": "completed", "Timeout": "25",
        }  # fmt: skip
        if machine_detection:
            fields["MachineDetection"] = "Enable"  # no Record, no Recording*: nothing of the call is kept
        headers = {"Authorization": self._auth, "Content-Type": "application/x-www-form-urlencoded"}
        try:
            code, raw = self._post(
                CALLS_API.format(sid=self._sid),
                headers,
                urllib.parse.urlencode(fields).encode(),
                self._timeout,
            )
        except (TimeoutError, OSError) as e:
            raise CallFailed(type(e).__name__) from None  # not retried: the call may have started
        if code >= 300:
            raise CallFailed(f"twilio answered {code}")
        try:
            return str(json.loads(raw)["sid"])
        except (ValueError, KeyError):
            raise CallFailed("no call id in the answer") from None


def to_e164(phone: str) -> str:
    digits = "".join(c for c in phone if c.isdigit())
    return "+91" + digits[-10:] if len(digits) <= 10 or digits.startswith("91") else "+" + digits


class VoiceChannel:
    def __init__(self, service: ConversationService, settings: Settings, placer: CallPlacer) -> None:
        self.service, self.s, self.placer = service, settings, placer
        self._replies: OrderedDict[tuple[str, int], str] = OrderedDict()  # (case, turn) -> the TwiML we sent
        self._silent: dict[str, int] = {}
        service.calls = self

    # ------------------------------------------------------------------ deciding to call

    def _quiet(self, now: datetime) -> bool:
        return in_quiet_hours(now, parse_clock(self.s.calls_quiet_start), parse_clock(self.s.calls_quiet_end))

    def _may_call(self, case_id: str) -> bool:
        """Everything except the time of day: allowed number, open conversation, no STOP, no person on it."""
        conv = self.service.conversation(case_id)
        conn = self.service.conn
        if conv is None or not conv.reminders or conv.stage not in ("asking", "confirming"):
            return False
        if db.case_opted_out(conn, case_id) or db.has_open_handoff(conn, case_id):
            return False
        phone = calls_db.customer_phone(conn, case_id)
        digits = "".join(c for c in (phone or "") if c.isdigit())[-10:]
        return len(digits) == 10 and digits in self.s.allowed_call_numbers()

    def plan(self, conv: object, via: str, now: datetime) -> str:
        """For the reminder step: "placed", "wait" (night), "busy" (a call is going), "desk" (the call failed and
        the case is already with the desk) or "no" (not for the phone: the desk as before)."""
        case_id = conv.case_id  # type: ignore[attr-defined]
        conn = self.service.conn
        row = calls_db.get(conn, case_id)
        if row is not None:
            if row.status in ACTIVE:
                if row.status == "pending":
                    return "wait"
                if now - datetime.fromisoformat(row.updated_at) < STALE_AFTER:
                    return "busy"
                calls_db.set_status(conn, case_id, "failed", now)  # no result ever came back
                db.audit(conn, case_id, str(uuid.uuid4()), "call", "no_result", {}, now)
            return "no"
        if not self._may_call(case_id):
            return "no"
        if self._quiet(now):
            return "wait"
        calls_db.create_pending(conn, case_id, via, now)
        return "placed" if self._place(case_id, now) else "desk"  # a failed call is already with the desk

    def on_delivery_failed(self, case_id: str, now: datetime) -> None:
        """A WhatsApp message could not be delivered: call without waiting for the reminder (at night, in the morning)."""
        if self._may_call(case_id) and calls_db.create_pending(
            self.service.conn, case_id, "delivery_failed", now
        ):
            db.audit(
                self.service.conn,
                case_id,
                str(uuid.uuid4()),
                "call",
                "wanted",
                {"via": "delivery_failed"},
                now,
            )
            if not self._quiet(now):
                self._place(case_id, now)

    def place_pending(self, now: datetime) -> int:
        placed = 0
        for case_id in calls_db.pending(self.service.conn):
            if not self._may_call(case_id):
                calls_db.set_status(self.service.conn, case_id, "canceled", now)
                db.audit(self.service.conn, case_id, str(uuid.uuid4()), "call", "canceled", {}, now)
            elif not self._quiet(now) and self._place(case_id, now):
                placed += 1
        return placed

    def _place(self, case_id: str, now: datetime) -> bool:
        conn, base = self.service.conn, self.s.public_base_url
        phone = calls_db.customer_phone(conn, case_id)
        token = self.service.chat_token(case_id)
        via = (calls_db.get(conn, case_id) or calls_db.CallRow("", "", "", "", None, 0, None, "")).via
        try:
            if not phone:
                raise CallFailed("no number")
            sid = self.placer.place(
                to_e164(phone),
                f"{base}/api/voice/answer/{token}",
                f"{base}/api/voice/status/{token}",
                self.s.calls_machine_detection,
            )
        except Exception as e:  # never retried (it might have rung); never logged with a number
            log.error("call not placed: %s (case %s)", type(e).__name__, case_id)
            calls_db.set_status(conn, case_id, "failed", now)
            db.audit(conn, case_id, str(uuid.uuid4()), "call", "failed", {"error": type(e).__name__}, now)
            self.service.to_desk(case_id, "call_failed")
            return False
        calls_db.set_status(conn, case_id, "queued", now, sid=sid)
        db.audit(conn, case_id, str(uuid.uuid4()), "call", "placed", {"via": via}, now)
        return True

    # ------------------------------------------------------------------ the call itself

    def _next_day(self, slot: str, now: datetime) -> date:
        """The first day, from today, on which this slot can still be booked: no Sunday, a same-day slot only
        before its cutoff. (The writer checks the same rules again: this only picks a sensible day to offer.)"""
        ist = now.astimezone(IST)
        for ahead in range(0, 4):
            day = ist.date() + timedelta(days=ahead)
            if day.weekday() == 6:
                continue
            if ahead == 0 and slot not in slots_left_today(now, self.s.cutoffs()):
                continue
            return day
        return ist.date() + timedelta(days=1)

    def _gather_url(self, token: str, n: int) -> str:
        return f"{self.s.public_base_url}/api/voice/gather/{token}/{n}"

    def answer(self, token: str, params: dict[str, str], now: datetime) -> str:
        case_id = self._case(token)
        conn, conv = self.service.conn, self.service.conversation(case_id)
        sid = params.get("CallSid") or None
        if conv is None:
            return vt.document(vt.say("en", vt.line("en", "none")), vt.hangup())
        lang = vt.phone_lang(conv.language)
        if params.get("AnsweredBy", "").startswith(("machine", "fax")):
            calls_db.set_status(conn, case_id, "voicemail", now, sid=sid)
            db.audit(conn, case_id, str(uuid.uuid4()), "call", "voicemail", {}, now)
            self.service.to_desk(case_id, "call_voicemail")
            return vt.document(vt.hangup())
        row = calls_db.get(conn, case_id)
        if row is None or row.status in calls_db.END_STATUSES:
            return vt.document(vt.hangup())  # an old or unknown call: do nothing
        n = row.turns or calls_db.next_turn(conn, case_id, now)
        if row.status != "in_progress":
            calls_db.set_status(conn, case_id, "in_progress", now, sid=sid)
            db.audit(conn, case_id, str(uuid.uuid4()), "call", "answered", {}, now)
        hello = vt.say(lang, vt.line(lang, "hello", brand=conv.brand))
        return vt.document(
            hello, vt.gather(lang, self._gather_url(token, n), vt.say(lang, vt.line(lang, "menu")))
        )

    def gather(self, token: str, n: int, params: dict[str, str], now: datetime) -> str:
        case_id = self._case(token)
        seen = self._replies.get((case_id, n))
        if seen is not None:
            return seen  # the same turn delivered again: the same answer, nothing done twice
        conn = self.service.conn
        row = calls_db.get(conn, case_id)
        if row is None or row.status != "in_progress" or n != row.turns:
            return vt.document(
                vt.hangup()
            )  # a turn that is not the current one (late or unknown): end quietly
        xml = self._turn(case_id, n, params, now)
        self._replies[(case_id, n)] = xml
        while len(self._replies) > 500:
            self._replies.popitem(last=False)
        return xml

    def _turn(self, case_id: str, n: int, params: dict[str, str], now: datetime) -> str:
        conn, svc = self.service.conn, self.service
        conv = svc.conversation(case_id)
        token = svc.chat_token(case_id)
        if conv is None:
            return self._end(case_id, "en", "none", now, "no_input", to_desk="call_state_lost")
        lang = vt.phone_lang(conv.language)
        digits, speech = params.get("Digits", "").strip(), params.get("SpeechResult", "").strip()
        if not digits and not speech:
            self._silent[case_id] = self._silent.get(case_id, 0) + 1
            if self._silent[case_id] >= 2:
                return self._end(case_id, lang, "none", now, "no_input", to_desk="call_no_input")
            return self._ask(case_id, lang, token, n, now, "unclear")
        self._silent[case_id] = 0
        sid = params.get("CallSid", "x")
        text: str | None
        if digits:
            if digits == "9":
                text = "STOP"
            elif digits == "0":
                return self._end(case_id, lang, "person", now, "person", to_desk="customer_asked_for_person")
            elif conv.stage == "confirming":
                text = {"1": "yes", "2": "no"}.get(digits)
            else:
                slot = KEY_TEXT.get(digits)
                day = self._next_day(slot, now) if slot else None
                text = (
                    f"{vt.day_word('en', day, now.astimezone(IST).date())} {slot}" if slot and day else None
                )
            if text is None:
                db.audit(conn, case_id, str(uuid.uuid4()), "call", "key", {"key": "other"}, now)
                return self._ask(case_id, lang, token, n, now, "unclear")
            db.audit(
                conn,
                case_id,
                str(uuid.uuid4()),
                "call",
                "key",
                {"key": digits if digits in "0123456789" else "?"},
                now,
            )
        else:
            text = speech
            db.audit(conn, case_id, str(uuid.uuid4()), "call", "speech", {"words": len(speech.split())}, now)
        try:
            with time_budget(self.s.calls_gemini_seconds):
                svc.handle(case_id, text, provider_message_id=f"call:{sid}:{n}")
        except ConversationNotFound:
            return self._end(case_id, lang, "none", now, "no_input", to_desk="call_state_lost")
        return self._after(case_id, lang, token, n, now, tried_slot=bool(digits and digits in KEY_TEXT))

    def _after(self, case_id: str, lang: str, token: str, n: int, now: datetime, *, tried_slot: bool) -> str:
        conv = self.service.conversation(case_id)
        assert conv is not None
        if conv.stage == "opted_out":
            return self._end(case_id, lang, "stopped", now, "stopped")
        if conv.stage == "handoff":
            return self._end(case_id, lang, "person", now, "person")
        today = self.service.now().astimezone(IST).date()
        if conv.stage == "booked" and conv.booked is not None:
            day, slot = vt.day_word(lang, conv.booked.day, today), vt.slot_word(lang, conv.booked.slot)
            return self._end(case_id, lang, "booked", now, "booked", fields={"day": day, "slot": slot})
        if conv.addr_stage != "none" or conv.rto_stage != "none" or conv.pay_stage != "none":
            return self._to_chat_or_desk(case_id, lang, token, now)
        if conv.stage == "confirming" and conv.proposal is not None:
            day, slot = vt.day_word(lang, conv.proposal.day, today), vt.slot_word(lang, conv.proposal.slot)
            nxt = calls_db.next_turn(self.service.conn, case_id, now)
            prompt = vt.say(lang, vt.line(lang, "readback", day=day, slot=slot))
            return vt.document(vt.gather(lang, self._gather_url(token, nxt), prompt))
        return self._ask(case_id, lang, token, n, now, "unavailable" if tried_slot else "unclear")

    def _ask(self, case_id: str, lang: str, token: str, n: int, now: datetime, first: str) -> str:
        nxt = calls_db.next_turn(self.service.conn, case_id, now)
        prompt = vt.say(lang, vt.line(lang, first)) + vt.say(lang, vt.line(lang, "menu"))
        return vt.document(vt.gather(lang, self._gather_url(token, nxt), prompt))

    def _to_chat_or_desk(self, case_id: str, lang: str, token: str, now: datetime) -> str:
        """A change of address (or a return, or paying online) is not for the phone: send the chat link when
        the customer has a chat open, else the desk."""
        conn = self.service.conn
        if db.channel_phone(conn, case_id):
            link = f"{self.s.public_base_url}/c/{token}"
            text = vt.line(lang, "chat_link", link=link)
            db.add_agent_message(
                conn, case_id, text, lang if lang in ("en", "hinglish", "hi", "ta") else "en", now
            )
            if self.service.on_system_message:
                self.service.on_system_message(case_id, [text])
            return self._end(case_id, lang, "link", now, "link_sent")
        return self._end(case_id, lang, "nolink", now, "person", to_desk="address_on_call")

    def _end(self, case_id: str, lang: str, key: str, now: datetime, outcome: str, *, to_desk: str | None = None,
             fields: dict[str, str] | None = None) -> str:  # fmt: skip
        conn = self.service.conn
        calls_db.set_status(conn, case_id, "in_progress", now, outcome=outcome)
        db.audit(conn, case_id, str(uuid.uuid4()), "call", "ended", {"outcome": outcome}, now)
        if to_desk:
            self.service.to_desk(case_id, to_desk)
        return vt.document(vt.say(lang, vt.line(lang, key, **(fields or {}))), vt.hangup())

    def status(self, token: str, params: dict[str, str], now: datetime) -> None:
        case_id = self._case(token)
        conn = self.service.conn
        row = calls_db.get(conn, case_id)
        if row is None or row.status in calls_db.END_STATUSES:
            return  # a repeat of a status we already took
        ts = {
            "completed": "completed",
            "busy": "busy",
            "no-answer": "no_answer",
            "failed": "failed",
            "canceled": "canceled",
        }
        status = ts.get(params.get("CallStatus", ""))
        if status is None:
            return
        calls_db.set_status(conn, case_id, status, now, sid=params.get("CallSid") or None)
        db.audit(conn, case_id, str(uuid.uuid4()), "call", status, {"outcome": row.outcome or "none"}, now)
        if (
            row.outcome in (None, "no_input")
            and status != "completed"
            or (status == "completed" and row.outcome is None)
        ):
            self.service.to_desk(
                case_id, "call_unanswered" if status != "completed" else "call_ended_without_result"
            )

    def _case(self, token: str) -> str:
        case_id = self.service.case_for_token(token)
        if case_id is None:
            raise HTTPException(404)
        return case_id


def install(
    app: FastAPI, settings: Settings, service: ConversationService, placer: CallPlacer | None
) -> None:
    """Mounts the phone webhooks only when the step is switched on and fully set (or a placer is injected)."""
    if not settings.voice_ready():
        return
    channel = VoiceChannel(
        service,
        settings,
        placer
        or TwilioCaller(settings.twilio_account_sid, settings.twilio_auth_token, settings.twilio_voice_from),
    )
    router = APIRouter(prefix="/api/voice")

    async def signed(request: Request) -> dict[str, str]:
        raw = (await request.body()).decode("utf-8", errors="replace")
        params = dict(urllib.parse.parse_qsl(raw, keep_blank_values=True))
        signature = request.headers.get("X-Twilio-Signature", "")
        url = settings.public_base_url + request.url.path
        if not signature or not verify_signature(settings.twilio_auth_token, url, params, signature):
            raise HTTPException(403)
        return params

    def xml(body: str) -> Response:
        return Response(body, media_type="text/xml")

    @router.post("/answer/{token}")
    async def answer(token: str, request: Request) -> Response:
        return xml(channel.answer(token, await signed(request), service.now()))

    @router.post("/gather/{token}/{n}")
    async def gather(token: str, n: int, request: Request) -> Response:
        return xml(channel.gather(token, n, await signed(request), service.now()))

    @router.post("/status/{token}")
    async def status(token: str, request: Request) -> Response:
        channel.status(token, await signed(request), service.now())
        return Response(status_code=204)

    app.include_router(router)
    app.state.voice = channel
