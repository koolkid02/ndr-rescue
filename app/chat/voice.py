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
import hashlib
import hmac
import json
import logging
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import OrderedDict
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any, Protocol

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


def _error_code(raw: bytes) -> str:
    """Twilio's own error number from a refusal ("error 21608"). Its message text is dropped: it can quote the number."""
    try:
        code = json.loads(raw).get("code")
    except (ValueError, AttributeError):
        return ""
    return f", error {int(code)}" if isinstance(code, int) else ""


class CallFailed(Exception):
    """Carries a status and Twilio's error number, never a phone number."""


class DemoCallRefused(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


class TwilioCaller:
    def __init__(
        self, account_sid: str, auth_token: str, from_number: str, *, post: Post = _urllib_post,
        timeout: float = 15.0, trial: bool = False,
    ) -> None:  # fmt: skip
        self._sid, self._from, self._post, self._timeout = account_sid, from_number, post, timeout
        self._trial = trial  # a trial account refuses most optional fields: send only the four it accepts
        self._auth = "Basic " + base64.b64encode(f"{account_sid}:{auth_token}".encode()).decode()

    def __repr__(self) -> str:
        return "TwilioCaller(<keys hidden>)"

    def place(self, to: str, answer_url: str, status_url: str, machine_detection: bool) -> str:
        fields = {"To": to, "From": self._from, "Url": answer_url, "StatusCallback": status_url}
        if not self._trial:  # no Record, no Recording*: nothing of the call is kept either way
            fields["StatusCallbackEvent"] = "completed"
            fields["Timeout"] = "25"
            if machine_detection:
                fields["MachineDetection"] = "Enable"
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
            raise CallFailed(f"twilio answered {code}{_error_code(raw)}")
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
        self._secrets: dict[str, str] = {}  # trial mode: the live call's secret, in memory only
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

    def _place(self, case_id: str, now: datetime, to_number: str | None = None) -> bool:
        conn, base = self.service.conn, self.s.public_base_url
        phone = to_number or calls_db.customer_phone(conn, case_id)
        token = self.service.chat_token(case_id)
        via = (calls_db.get(conn, case_id) or calls_db.CallRow("", "", "", "", None, 0, None, "")).via
        query = ""
        if (
            self.s.calls_trial_mode
        ):  # a secret made for this one call; only its hash is kept, and only until it ends
            secret = secrets.token_urlsafe(24)
            calls_db.set_secret(conn, case_id, _hash(secret))
            self._secrets[case_id] = secret
            query = f"?k={secret}"
        try:
            if not phone:
                raise CallFailed("no number")
            sid = self.placer.place(
                to_e164(phone),
                f"{base}/api/voice/answer/{token}{query}",
                f"{base}/api/voice/status/{token}{query}",
                self.s.calls_machine_detection,
            )
        except Exception as e:  # never retried (it might have rung)
            detail = (
                str(e) if isinstance(e, CallFailed) else ""
            )  # a status and Twilio's error number, no number
            log.error("call not placed: %s %s (case %s)", type(e).__name__, detail, case_id)
            calls_db.set_status(conn, case_id, "failed", now)
            self._secrets.pop(case_id, None)
            db.audit(
                conn,
                case_id,
                str(uuid.uuid4()),
                "call",
                "failed",
                {"error": type(e).__name__, "detail": detail},
                now,
            )
            if via != "demo":
                self.service.to_desk(case_id, "call_failed")
            return False
        calls_db.set_status(conn, case_id, "queued", now, sid=sid)
        db.audit(conn, case_id, str(uuid.uuid4()), "call", "placed", {"via": via}, now)
        return True

    # ------------------------------------------------------------------ the console's demo button

    def demo_ready(self) -> bool:
        return self.s.demo_call_ready()

    def call_demo(self, case_id: str, now: datetime) -> None:
        """Ring DEMO_CALL_NUMBER for a demo case, now, as often as asked. Demo cases only; the STOP and night rules
        stay. The number is never shown, logged or stored: the case's own (made-up) number is not used."""
        conn = self.service.conn
        if not self.s.demo_call_ready():
            raise DemoCallRefused("not_set_up")
        if not (calls_db.awb_of(conn, case_id) or "").startswith("DEMO"):
            raise DemoCallRefused("not_demo")
        conv = self.service.conversation(case_id)
        if db.case_opted_out(conn, case_id):
            raise DemoCallRefused("stopped")
        if conv is None or conv.stage not in ("asking", "confirming"):
            raise DemoCallRefused("finished")
        if self._quiet(now):
            raise DemoCallRefused("night")
        row = calls_db.get(conn, case_id)
        if (
            row
            and row.status in ("queued", "in_progress")
            and now - datetime.fromisoformat(row.updated_at) < STALE_AFTER
        ):
            raise DemoCallRefused("ringing")
        calls_db.restart_demo(conn, case_id, now)
        for key in [k for k in self._replies if k[0] == case_id]:
            del self._replies[key]
        self._silent.pop(case_id, None)
        db.audit(conn, case_id, str(uuid.uuid4()), "call", "wanted", {"via": "demo"}, now)
        if not self._place(case_id, now, to_number=self.s.demo_call_number):
            raise DemoCallRefused("not_placed")

    def trial_ok(self, token: str, secret: str, params: dict[str, str]) -> bool:
        """CALLS_TRIAL_MODE only: an unsigned request is believed if it carries this call's own secret, our account
        SID and the call SID we got when we placed it, and the call has not ended. All three must match."""
        if not self.s.calls_trial_mode or not secret:
            return False
        case_id = self.service.case_for_token(token)
        info = calls_db.secret_hash(self.service.conn, case_id) if case_id else None
        if info is None or not case_id:
            return False
        stored, sid, status = info
        if not stored or not sid or status not in ("queued", "in_progress"):
            return False
        ok = (
            hmac.compare_digest(stored, _hash(secret))
            and hmac.compare_digest(params.get("CallSid", ""), sid)
            and hmac.compare_digest(params.get("AccountSid", ""), self.s.twilio_account_sid)
        )
        if ok:
            db.audit(
                self.service.conn,
                case_id,
                str(uuid.uuid4()),
                "call",
                "unsigned_trial_accepted",
                {},
                self.service.now(),
            )
        return ok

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
        secret = self._secrets.get(token.partition(".")[0])
        return f"{self.s.public_base_url}/api/voice/gather/{token}/{n}" + (f"?k={secret}" if secret else "")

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
            self._desk(case_id, "call_voicemail")
            return vt.document(vt.hangup())
        row = calls_db.get(conn, case_id)
        if row is None or row.status in calls_db.END_STATUSES:
            return vt.document(vt.hangup())  # an old or unknown call: do nothing
        n = row.turns or calls_db.next_turn(conn, case_id, now)
        if row.status != "in_progress":
            calls_db.set_status(conn, case_id, "in_progress", now, sid=sid)
            db.audit(conn, case_id, str(uuid.uuid4()), "call", "answered", {}, now)
        hello = vt.say(lang, vt.line(lang, "hello", brand=conv.brand))
        ask = vt.say(lang, vt.line(lang, "ask"))  # "just tell me when you would like it, or press a key"
        return vt.document(hello, vt.gather(lang, self._gather_url(token, n), ask))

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
        return self._after(
            case_id, lang, token, n, now, tried_slot=bool(digits and digits in KEY_TEXT), speech=speech
        )

    def _after(
        self,
        case_id: str,
        lang: str,
        token: str,
        n: int,
        now: datetime,
        *,
        tried_slot: bool,
        speech: str = "",
    ) -> str:
        conv = self.service.conversation(case_id)
        assert conv is not None
        if conv.stage == "opted_out":
            return self._end(case_id, lang, "stopped", now, "stopped")
        if conv.stage == "handoff":  # a person will take it: a question just asked is still answered first
            return self._end(case_id, lang, "person", now, "person", before=self._answers(conv, lang, speech))
        today = self.service.now().astimezone(IST).date()
        if conv.stage == "booked" and conv.booked is not None:
            day, slot = vt.day_word(lang, conv.booked.day, today), vt.slot_word(lang, conv.booked.slot)
            return self._end(case_id, lang, "booked", now, "booked", fields={"day": day, "slot": slot})
        if conv.addr_stage != "none" or conv.rto_stage != "none" or conv.pay_stage != "none":
            return self._to_chat_or_desk(case_id, lang, token, now, self._answers(conv, lang, speech))
        answers = self._answers(conv, lang, speech)  # a question was asked: answer it in phone words
        if conv.stage == "confirming" and conv.proposal is not None:
            day, slot = vt.day_word(lang, conv.proposal.day, today), vt.slot_word(lang, conv.proposal.slot)
            nxt = calls_db.next_turn(self.service.conn, case_id, now)
            prompt = "".join(vt.say(lang, a) for a in answers) + vt.say(
                lang, vt.line(lang, "readback", day=day, slot=slot)
            )
            return vt.document(vt.gather(lang, self._gather_url(token, nxt), prompt))
        if (
            answers
        ):  # the answer, then the one question: which day and time (no key list: nothing was misunderstood)
            nxt = calls_db.next_turn(self.service.conn, case_id, now)
            prompt = "".join(vt.say(lang, a) for a in [*answers, vt.line(lang, "when")])
            return vt.document(vt.gather(lang, self._gather_url(token, nxt), prompt))
        return self._ask(case_id, lang, token, n, now, "unavailable" if tried_slot else "unclear")

    def _answers(self, conv: Any, lang: str, speech: str) -> list[str]:
        """What the turn function answered, in phone wording. The chat texts are never read out (they name the item
        and the amount): each answering key has a phone sentence. A reply the model wrote (reply_policy: free) is
        spoken only if it passes the same check the phone applies to everything: no digits, item or name."""
        info = self.service.last_turn.get(conv.case_id)
        out: list[str] = []
        if info is not None:
            for i, key in enumerate(info.keys):
                free = i < len(info.policies) and info.policies[i] == "free" and i < len(info.texts)
                if free and self._phone_safe(conv, info.texts[i]):
                    out.append(info.texts[i])
                elif key in vt.ANSWER_KEYS:
                    out.append(vt.line(lang, key, brand=conv.brand))
            if not out:  # the turn has no answer for it ("why did it fail", "I already paid"): the phone does
                question = vt.phone_question(speech)
                why = vt.WHY_BY_REASON.get(conv.reason_code)
                if question == "paid":
                    out.append(vt.line(lang, "paid"))
                elif question == "why" and why:
                    out.append(vt.line(lang, why))
        return out

    def _phone_safe(self, conv: Any, text: str) -> bool:
        """A model-worded reply may be spoken only if it names nothing about the order: no digit (amount, house
        number, date), no item, no customer name, and short."""
        if len(text.split()) >= 20 or re.search(r"\d|₹", text):
            return False
        low = text.lower()
        name = (db.customer_name(self.service.conn, conv.case_id) or "").lower()
        parts = [conv.item.lower(), *(w for w in name.split() if len(w) > 2)]
        return not any(p and p in low for p in parts)

    def _ask(self, case_id: str, lang: str, token: str, n: int, now: datetime, first: str) -> str:
        nxt = calls_db.next_turn(self.service.conn, case_id, now)
        prompt = vt.say(lang, vt.line(lang, first)) + vt.say(lang, vt.line(lang, "menu"))
        return vt.document(vt.gather(lang, self._gather_url(token, nxt), prompt))

    def _to_chat_or_desk(
        self, case_id: str, lang: str, token: str, now: datetime, answers: list[str] | None = None
    ) -> str:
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
            return self._end(case_id, lang, "link", now, "link_sent", before=answers)
        return self._end(case_id, lang, "nolink", now, "person", to_desk="address_on_call", before=answers)

    def _end(self, case_id: str, lang: str, key: str, now: datetime, outcome: str, *, to_desk: str | None = None,
             fields: dict[str, str] | None = None, before: list[str] | None = None) -> str:  # fmt: skip
        conn = self.service.conn
        calls_db.set_status(conn, case_id, "in_progress", now, outcome=outcome)
        calls_db.set_secret(conn, case_id, None)  # the call is over: its secret is worth nothing
        self._secrets.pop(case_id, None)
        db.audit(conn, case_id, str(uuid.uuid4()), "call", "ended", {"outcome": outcome}, now)
        if to_desk:
            self._desk(case_id, to_desk)
        said = [vt.say(lang, t) for t in (before or [])]  # an answer to a question, then the goodbye
        return vt.document(*said, vt.say(lang, vt.line(lang, key, **(fields or {}))), vt.hangup())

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
            self._desk(case_id, "call_unanswered" if status != "completed" else "call_ended_without_result")

    _NOT_ANSWERED = (
        "call_unanswered",
        "call_voicemail",
        "call_ended_without_result",
        "call_no_input",
        "call_state_lost",
    )

    def _desk(self, case_id: str, reason: str) -> None:
        """Hand the case to the desk. A demo call that nobody answered leaves the demo case as it was, so the button
        can ring again; a person pressed for (0), an address, a STOP are real outcomes and are never skipped."""
        row = calls_db.get(self.service.conn, case_id)
        if row is not None and row.via == "demo" and reason in self._NOT_ANSWERED:
            return
        self.service.to_desk(case_id, reason)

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

    async def signed(request: Request, token: str) -> dict[str, str]:
        raw = (await request.body()).decode("utf-8", errors="replace")
        params = dict(urllib.parse.parse_qsl(raw, keep_blank_values=True))
        signature = request.headers.get("X-Twilio-Signature", "")
        query = request.url.query
        url = settings.public_base_url + request.url.path + (f"?{query}" if query else "")
        if signature:  # a signature that does not check out is refused, in every mode
            if not verify_signature(settings.twilio_auth_token, url, params, signature):
                raise HTTPException(403)
            return params
        if channel.trial_ok(token, request.query_params.get("k", ""), params):  # CALLS_TRIAL_MODE only
            return params
        raise HTTPException(403)

    def xml(body: str) -> Response:
        return Response(body, media_type="text/xml")

    @router.post("/answer/{token}")
    async def answer(token: str, request: Request) -> Response:
        return xml(channel.answer(token, await signed(request, token), service.now()))

    @router.post("/gather/{token}/{n}")
    async def gather(token: str, n: int, request: Request) -> Response:
        return xml(channel.gather(token, n, await signed(request, token), service.now()))

    @router.post("/status/{token}")
    async def status(token: str, request: Request) -> Response:
        channel.status(token, await signed(request, token), service.now())
        return Response(status_code=204)

    app.include_router(router)
    app.state.voice = channel
