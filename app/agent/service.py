"""Starts conversations and runs one customer message at a time through the graph."""

from __future__ import annotations

import dataclasses
import hashlib
import hmac
import logging
import secrets
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.agent.address_flow import DEFAULT_NEEDS, needs_from_remark
from app.agent.conversation import Conversation
from app.agent.graph import Runtime, TurnState, build_graph, compose, handoff, perform_opt_out, settle
from app.agent.ports import PincodeStatus
from app.agent.resolve.intent import detect_opt_out
from app.agent.rules import RuleViolation, in_quiet_hours, parse_clock, validate_reattempt
from app.config import Settings
from app.db import conversations as db
from app.demo.tms import DEMO_KEY, DemoTms
from app.llm.intent import IntentClassifier
from app.messages.templates import render
from app.privacy.masker import mask_turn
from app.privacy.safe_text import GuardBlocked
from app.privacy.scripts import Lang
from app.tms.address_writes import AddressWriter
from app.tms.client import HttpTmsClient
from app.tms.errors import TmsError, TmsNotFound
from app.tms.models import NdrRecord, Transport
from app.tms.payment_writes import PaymentWriter
from app.tms.ratelimit import RateLimiter
from app.tms.rto_writes import RtoWriter
from app.tms.writes import OptOutWriter, RescheduleWriter

log = logging.getLogger("ndr.service")

_OPENINGS = {
    "CUSTOMER_NOT_REACHABLE": "open_reach",
    "FUTURE_DELIVERY_REQUESTED": "open_future",
    "ADDRESS_ISSUE": "open_address",
    "CUSTOMER_REFUSED": "open_refused",
    "COD_NOT_READY": "open_cod",
}
_KNOWN_LANGS = ("en", "hinglish", "hi", "ta", "te", "kn")


class NdrNotFound(Exception):
    """The TMS has no open NDR for that AWB."""


DESK_ACTIONS = ("reattempt", "address_update", "prepaid", "rto")


MAX_DEMO_CASES = 30


class DemoLimit(Exception):
    pass


class CustomerOptedOut(Exception):
    """The customer sent STOP: nothing may be sent to them, by the agent or the desk."""


class CaseAlreadyClosed(Exception):
    pass


class DeskCloseRefused(Exception):
    """The desk's input breaks a rule (no day, a Sunday, a bad pincode): nothing was written."""


@dataclasses.dataclass(frozen=True)
class DeskFields:
    day: date | None = None
    slot: str | None = None
    line1: str | None = None
    landmark: str | None = None
    city: str | None = None
    pincode: str | None = None


class ConversationNotFound(Exception):
    pass


@dataclasses.dataclass(frozen=True)
class TurnInfo:
    """What the last turn answered with, for a channel that cannot read the chat texts out (the phone):
    the reply keys, who wrote each reply (fixed, mixed or free), and the texts."""

    keys: tuple[str, ...]
    policies: tuple[str, ...]
    texts: tuple[str, ...]


class ConversationService:
    def __init__(
        self,
        settings: Settings,
        conn: Any,
        *,
        transport_factory: Callable[[], Transport],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], None] = time.sleep,
        classifier: IntentClassifier | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._monotonic = monotonic  # the rate limiters read this clock (a test gives them a fake one)
        self._settings, self._transport_factory, self._sleep = settings, transport_factory, sleep
        self._pkey = settings.phone_hash_key or secrets.token_hex(16)
        # `_lock` only guards the in-memory dictionaries and is never held across a network or model call.
        # Each conversation has its own lock, so one slow call holds up that conversation and nothing else.
        self._lock = threading.RLock()
        self._conv_locks: dict[str, threading.RLock] = {}
        self._limiters: dict[str, RateLimiter] = {}  # per TMS key, in memory only
        self._rt = Runtime(
            conn,
            clock,
            settings.raw_retention_days,
            classifier=classifier,
            cutoffs=settings.cutoffs(),
            stop_confidence=settings.llm_stop_confidence,
            free_replies=settings.free_replies,
        )
        self._graph = build_graph(self._rt)
        self._demo = DemoTms(self._rt.today)
        self.started_at = self._rt.clock()  # for "since last restart" in the console
        self.on_system_message: Callable[[str, list[str]], None] | None = None  # background messages
        self._rt.notify = self._notify
        self.last_turn: dict[str, TurnInfo] = {}
        self.calls: Any = None  # the phone step (app/chat/voice.py), when switched on
        self.on_desk_reply: Callable[[str, str], None] | None = None  # a chat channel pushes the desk's words
        self._by_ndr: dict[str, str] = {}

    def _lock_for(self, case_id: str) -> Any:
        with self._lock:
            return self._conv_locks.setdefault(case_id, threading.RLock())

    def client_for(self, api_key: str) -> HttpTmsClient:
        return self._client_for(api_key)

    def _client_for(self, api_key: str) -> HttpTmsClient:
        with self._lock:
            limiter = self._limiters.setdefault(
                api_key,
                RateLimiter(10**9, clock=self._monotonic, sleep=self._sleep)
                if api_key == DEMO_KEY
                else RateLimiter(clock=self._monotonic, sleep=self._sleep),
            )  # the sample TMS is in memory: the 30-a-minute sandbox limit does not apply to it
        transport = self._demo if api_key == DEMO_KEY else self._transport_factory()  # samples never leave
        return HttpTmsClient(transport, api_key, limiter=limiter, sleep=self._sleep)

    def _notify(self, case_id: str, texts: list[str]) -> None:
        if self.on_system_message is not None:
            try:
                self.on_system_message(case_id, texts)
            except Exception as e:  # the messages are in the thread either way
                log.error("system message push failed: %s (case %s)", type(e).__name__, case_id)

    def create_demo_case(self, index: int) -> tuple[str, list[str]]:
        """One sample case (the kind is chosen by `index`) and its opening messages."""
        if self._demo.count() + 1 > MAX_DEMO_CASES:
            raise DemoLimit
        (awb,) = self._demo.seed([index % 5])
        return self.start(awb, DEMO_KEY)

    @property
    def conn(self) -> sqlite3.Connection:
        conn: sqlite3.Connection = self._rt.conn
        return conn

    def now(self) -> datetime:
        return self._rt.clock()

    def language_of(self, case_id: str) -> Lang | None:
        conv = self._rt.conversations.get(case_id)
        return conv.language if conv else None

    def create_demo_cases(self) -> list[dict[str, str]]:
        """Five clearly labelled sample cases (one per NDR reason) on the in-memory sample TMS."""
        if self._demo.count() + 5 > MAX_DEMO_CASES:
            raise DemoLimit
        out = []
        for awb in self._demo.seed():
            case_id, _texts = self.start(awb, DEMO_KEY)
            out.append({"case_id": case_id, "awb": awb, "chat_link": f"/c/{self.chat_token(case_id)}"})
        return out

    # ------------------------------------------------------------------ first message

    def _tenant(self, api_key: str) -> str:
        """A keyed hash of the TMS key: it scopes cases, local writes and opt-outs to that key without the
        key itself ever being stored or logged."""
        return hmac.new(self._pkey.encode(), api_key.encode(), hashlib.sha256).hexdigest()[:16]

    def start(self, awb: str, api_key: str) -> tuple[str, list[str]]:
        client = self._client_for(api_key)
        ndr = client.get_ndr(
            awb
        )  # network, no lock held; raises TmsAuthError / TmsUnavailable for the caller
        if ndr is None:
            raise NdrNotFound
        return self._open(client, ndr, api_key, reminders=False)

    def scoped_ndr_id(self, api_key: str, ndr_id: str) -> str:
        return f"{self._tenant(api_key)}:{ndr_id}"

    def start_from_ndr(self, ndr: NdrRecord, api_key: str) -> tuple[str, list[str]] | None:
        """Start the case for an NDR the poller read from the list, once: None if it was started before. The
        conversation gets reminders (an eval-hook one never does). Returns (case id, opening messages)."""
        if db.case_exists_for_ndr(self._rt.conn, self.scoped_ndr_id(api_key, ndr.ndr_id)):
            return None
        return self._open(self._client_for(api_key), ndr, api_key, reminders=True)

    def set_reminders(self, case_id: str, on: bool = True) -> None:
        conv = self._rt.conversations.get(case_id)
        if conv is not None:
            conv.reminders = on

    def _open(
        self, client: HttpTmsClient, ndr: NdrRecord, api_key: str, *, reminders: bool
    ) -> tuple[str, list[str]]:
        tenant = self._tenant(api_key)
        # Everything stored locally (case, writes, keys, phone hash, opt-out) is scoped to this TMS key.
        ndr = dataclasses.replace(ndr, ndr_id=f"{tenant}:{ndr.ndr_id}")
        conn, now = self._rt.conn, self._rt.clock()
        case_id, phash, _ = db.create_case(conn, ndr, f"{self._pkey}:{tenant}", now)
        lang: Lang | None = ndr.preferred_language if ndr.preferred_language in _KNOWN_LANGS else None  # type: ignore[assignment]
        conv = Conversation(
            id=case_id, case_id=case_id, ndr_id=ndr.ndr_id, awb=ndr.awb, brand=ndr.brand,
            item=ndr.item_names[0] if ndr.item_names else "order", reason_code=ndr.reason_code,
            phone_hash=phash, api_key=api_key, client=client,
            writer=RescheduleWriter(client, conn, now=self._rt.clock, cutoffs=self._rt.cutoffs),
            optout=OptOutWriter(client, conn), language=lang, amount=ndr.cod_amount or 0,
            addr_writer=AddressWriter(client, conn, now=self._rt.clock),
            rto_writer=RtoWriter(client, conn), pay_writer=PaymentWriter(client, conn), reminders=reminders,
        )  # fmt: skip
        if ndr.reason_code == "ADDRESS_ISSUE":  # confirm the address on file before booking
            conv.address_ok, conv.addr_stage = False, "confirm_file"
            conv.needs = needs_from_remark(ndr.courier_remark)
        else:
            conv.needs = frozenset(DEFAULT_NEEDS)
        if ndr.reason_code == "COD_NOT_READY":
            conv.pay_stage = "offer"  # the opening asks: pay online, or another slot?
        opted = db.opted_out(conn, phash) or self._shipment_opted_out(client, ndr.awb)  # may call the TMS
        with self._lock_for(case_id):  # only this conversation waits, and only for the bookkeeping below
            with self._lock:
                self._rt.conversations[case_id] = conv
            if opted:
                db.add_opt_out(conn, phash, case_id, now)
                conv.stage = "opted_out"
                db.set_case(conn, case_id, "closed", outcome="opt_out")
                return case_id, []  # checked before every send: never message an opted-out customer
            # Starting an AWB again (the same key) begins a fresh conversation and always opens: whatever
            # happened before, the writers still count what was already written for this case.
            return case_id, self._opening(conv)

    @staticmethod
    def _shipment_opted_out(client: HttpTmsClient, awb: str) -> bool:
        try:
            return client.get_shipment(awb).opted_out
        except TmsNotFound:
            return False
        except TmsError:
            return False  # cannot tell; the local table is the backstop

    def _opening(self, conv: Conversation) -> list[str]:
        key = _OPENINGS.get(conv.reason_code, "open_other")
        extra = {"address": "file"} if key == "open_address" else {}
        template, text = compose(self._rt, conv, key, extra)
        db.add_agent_message(
            self._rt.conn, conv.case_id, template, conv.language, self._rt.clock(), rendered=text
        )
        db.set_case(self._rt.conn, conv.case_id, "messaged")
        return [text]

    # ------------------------------------------------------------------ every later message

    def handle(self, conversation_id: str, text: str, provider_message_id: str | None = None) -> list[str]:
        with self._lock:
            if conversation_id not in self._rt.conversations:
                raise ConversationNotFound
        with self._lock_for(conversation_id):  # one message at a time per conversation, others run freely
            conv = self._rt.conversations[conversation_id]
            if not text.strip():
                return []  # empty noise: no reply, no work
            retention = self._settings.raw_retention_days
            try:
                mid = db.add_customer_message(
                    self._rt.conn, conv.case_id, text, retention, self._rt.clock(), provider_message_id
                )
            except sqlite3.IntegrityError:
                return []  # the same delivery again (the provider message id is unique): nothing to do
            trace = str(uuid.uuid4())
            state: TurnState = {"conversation_id": conv.id, "message_id": mid, "trace_id": trace}
            try:
                out = self._graph.invoke(state)
            except Exception as e:  # never leave the customer with a 500 or a half-done booking
                log.error("turn failed: %s (trace %s)", type(e).__name__, trace)  # class only: no text
                if conv.stage == "opted_out":
                    return []
                if detect_opt_out(text)[0] == "opt_out":  # STOP must work even when a node breaks
                    return [
                        render(k, conv.language)
                        for k, _ in perform_opt_out(self._rt, conv, trace, via="fallback")
                    ]
                handoff(self._rt, conv, "internal_error")
                return [render("handoff", conv.language)]
            replies: list[str] = out.get("replies", [])
            self.last_turn[conversation_id] = TurnInfo(
                tuple(k for k, _ in out.get("reply_keys", [])),
                tuple(out.get("reply_policies", [])),
                tuple(replies),
            )
            return replies

    def recover(self) -> None:
        """After a restart: settle writes that were saved but never confirmed."""
        with self._lock:
            convs = list(self._rt.conversations.values())
        for conv in convs:
            lock = self._lock_for(conv.case_id)
            if not lock.acquire(blocking=False):
                continue  # mid-turn (maybe waiting on a slow call): it settles itself or on the next pass
            try:
                settle(self._rt, conv)  # this case's writes only, with this case's own TMS client
            finally:
                lock.release()

    # ------------------------------------------------------------------ the reminder pass

    def run_reminders(self) -> dict[str, int]:
        """One reminder after `reminder_after_minutes` without a reply, then the desk after
        `reminder_desk_after_minutes` more. Only conversations with reminders on (polled and WhatsApp cases,
        never an eval-hook one). Never after STOP or a handoff, and no reminder at night (IST, configurable):
        it waits for the morning. Each case is looked at inside its own lock, just before anything is sent."""
        now = self._rt.clock()
        done: dict[str, int] = {"reminded": 0, "to_desk": 0}
        rows = self._rt.conn.execute(
            "SELECT id, reminder_count FROM cases WHERE state IN ('messaged', 'replied', 'confirming')"
        ).fetchall()
        for case_id, reminded in rows:
            conv = self._rt.conversations.get(case_id)
            if conv is None or not conv.reminders:
                continue
            with self._lock_for(case_id):
                kind = self._reminder_step(conv, int(reminded), now)
            if kind:
                done[kind] = done.get(kind, 0) + 1
        if self.calls is not None:
            placed = self.calls.place_pending(now)  # a failed WhatsApp delivery waits here through the night
            if placed:
                done["called"] = done.get("called", 0) + placed
        return done

    def _reminder_step(self, conv: Conversation, reminded: int, now: datetime) -> str | None:
        s, conn, cid = self._settings, self._rt.conn, conv.case_id
        if (
            conv.stage not in ("asking", "confirming")
            or db.case_opted_out(conn, cid)
            or db.has_open_handoff(conn, cid)
        ):
            return None  # a person has it, or the customer said STOP
        seen = db.last_message_times(conn, cid)
        agent = seen.get("agent")
        if agent is None or "desk" in seen or ("customer" in seen and seen["customer"] >= agent):
            return None  # nothing was asked, the desk is in it, or the customer wrote last (we owe the reply)
        if reminded == 0:
            if now < agent + timedelta(minutes=s.reminder_after_minutes) or in_quiet_hours(
                now, parse_clock(s.reminder_quiet_start), parse_clock(s.reminder_quiet_end)
            ):
                return None
            text = render("reminder", conv.language, brand=conv.brand, item=conv.item)
            db.add_agent_message(conn, cid, text, conv.language, now)
            db.mark_reminded(conn, cid, now + timedelta(minutes=s.reminder_desk_after_minutes))
            db.audit(conn, cid, str(uuid.uuid4()), "reminder", "sent", {}, now)
            self._notify(cid, [text])
            return "reminded"
        if now >= agent + timedelta(minutes=s.reminder_desk_after_minutes):
            if self.calls is not None:  # one phone call before the desk: placed, waiting, or not allowed
                verdict = self.calls.plan(conv, "reminder", now)
                if verdict == "placed":
                    return "called"
                if verdict in ("wait", "busy"):
                    return None
                if verdict == "desk":
                    return "to_desk"
            handoff(self._rt, conv, "no_reply_after_reminder")
            db.audit(conn, cid, str(uuid.uuid4()), "reminder", "to_desk", {}, now)
            return "to_desk"
        return None

    # ------------------------------------------------------------------ the phone step

    def conversation(self, case_id: str) -> Conversation | None:
        return self._rt.conversations.get(case_id)

    def lock(self, case_id: str) -> Any:
        return self._lock_for(case_id)

    def to_desk(self, case_id: str, reason: str) -> None:
        """Hand a case to the desk (once; never after STOP)."""
        with self._lock_for(case_id):
            conv = self._rt.conversations.get(case_id)
            if (
                conv is None
                or conv.stage in ("opted_out", "handoff")
                or db.case_opted_out(self._rt.conn, case_id)
            ):
                return
            handoff(self._rt, conv, reason)

    # ------------------------------------------------------------------ desk actions (the console)

    def _case_exists(self, case_id: str) -> bool:
        return self._rt.conn.execute("SELECT 1 FROM cases WHERE id = ?", (case_id,)).fetchone() is not None

    def _desk_audit(self, case_id: str, decision: str, details: dict[str, object]) -> None:
        db.audit(self._rt.conn, case_id, str(uuid.uuid4()), "desk", decision, details, self._rt.clock())

    def takeover(self, case_id: str, desk: str) -> bool:
        """The desk takes the case: the agent stops answering at once. False if another desk user holds it."""
        with self._lock_for(case_id):
            if not self._case_exists(case_id):
                raise ConversationNotFound
            if not db.claim_handoff(self._rt.conn, case_id, desk, self._rt.clock()):
                return False
            conv = self._rt.conversations.get(case_id)
            if conv is not None and conv.stage != "opted_out":
                conv.stage, conv.proposal, conv.pending = "handoff", None, None
            db.set_case(self._rt.conn, case_id, "handoff")
            db.audit(
                self._rt.conn, case_id, str(uuid.uuid4()), "desk", "takeover", {"by": desk}, self._rt.clock()
            )
            return True

    def desk_reply(self, case_id: str, text: str, desk: str) -> str:
        """Record a desk message (masked, like every message) and push it to the customer's channel. Returns
        "recorded" or "blocked". Refused for an opted-out customer, checked here inside the conversation lock
        right before anything is stored or sent, so a STOP being handled at the same moment wins."""
        with self._lock_for(case_id):
            if not self._case_exists(case_id):
                raise ConversationNotFound
            conv = self._rt.conversations.get(case_id)
            if (conv is not None and conv.stage == "opted_out") or db.case_opted_out(self._rt.conn, case_id):
                raise CustomerOptedOut
            name = db.customer_name(self._rt.conn, case_id)
            try:
                masked: str | None = str(mask_turn([text], name).messages[0].text)
                reason = None
            except GuardBlocked as e:
                masked, reason = None, e.rule_id
            db.add_desk_message(self._rt.conn, case_id, masked, reason, self._rt.clock(), raw=text)
            self._desk_audit(case_id, "reply", {"by": desk, "blocked": masked is None})
            if masked is not None and self.on_desk_reply is not None:
                try:
                    self.on_desk_reply(case_id, text)  # a chat channel (WhatsApp) pushes it to the customer
                except Exception as e:  # the reply is recorded either way
                    log.error("desk reply push failed: %s (case %s)", type(e).__name__, case_id)
            return "recorded" if masked is not None else "blocked"

    def desk_close(
        self, case_id: str, outcome: str, desk: str, fields: DeskFields | None = None
    ) -> tuple[str, str]:
        """The desk ends the case. A TMS action (re-attempt, address, prepaid, return) goes through the same
        write-ahead writers as the agent's own, so it has an Idempotency-Key and is read back; the case is
        then resolved with that outcome. If the write cannot be made or is not confirmed (no live connection
        after a restart, the TMS refused, the answer was lost) the case is recorded as "closed, no TMS
        change" and counts as no rescue. Returns (the outcome recorded, "confirmed" or "none")."""
        fields = fields or DeskFields()
        with self._lock_for(case_id):
            if not self._case_exists(case_id):
                raise ConversationNotFound
            state = self._rt.conn.execute("SELECT state FROM cases WHERE id = ?", (case_id,)).fetchone()[0]
            if state in ("resolved", "closed"):
                raise CaseAlreadyClosed
            now = self._rt.clock()
            conv = self._rt.conversations.get(case_id)
            final, tms = outcome, "none"
            if outcome in DESK_ACTIONS:
                self._check_desk_fields(conv, outcome, fields)  # refused (422) before anything is written
                if conv is not None and conv.stage != "opted_out" and self._desk_write(conv, outcome, fields):
                    tms = "confirmed"
                else:
                    final = "closed_no_tms_change"
            done = tms == "confirmed"  # a confirmed return is resolved too
            db.set_case(self._rt.conn, case_id, "resolved" if done else "closed", outcome=final,
                        resolved_at=now if done else None)  # fmt: skip
            db.close_handoffs(self._rt.conn, case_id, now)
            if conv is not None and conv.stage != "opted_out":
                conv.stage = "handoff"  # the agent stays silent
            db.audit(
                self._rt.conn, case_id, str(uuid.uuid4()), "desk", "close",
                {"by": desk, "outcome": final, "asked": outcome, "tms": tms}, now,
            )  # fmt: skip
        return final, tms

    def _check_desk_fields(self, conv: Conversation | None, outcome: str, f: DeskFields) -> None:
        if outcome == "reattempt":
            if f.day is None or f.slot is None:
                raise DeskCloseRefused("day_and_slot_needed")
            try:
                validate_reattempt(f.day, f.slot, self._rt.today(), self._rt.clock(), self._rt.cutoffs)
            except RuleViolation as e:
                raise DeskCloseRefused(str(e)) from None
        if outcome == "address_update":
            if not f.line1 or not (f.pincode and f.pincode.isdigit() and len(f.pincode) == 6):
                raise DeskCloseRefused("address_needs_line1_and_6_digit_pincode")
            if conv is not None and conv.client.check(f.pincode) is not PincodeStatus.SERVICEABLE:
                raise DeskCloseRefused("pincode_not_serviceable")

    def _desk_write(self, conv: Conversation, outcome: str, f: DeskFields) -> bool:
        """Run one write through the conversation's own writer. True only if the TMS confirmed it."""
        try:
            if outcome == "reattempt":
                assert f.day is not None and f.slot is not None
                out = conv.writer.reschedule(conv.case_id, conv.ndr_id, conv.awb, f.day, f.slot)
            elif outcome == "prepaid":
                out = conv.pay_writer.switch(conv.case_id, conv.ndr_id, conv.awb)
            elif outcome == "rto":
                out = conv.rto_writer.mark(conv.case_id, conv.ndr_id, conv.awb, "desk_closed")
            else:
                parts = {"line1": f.line1, "landmark": f.landmark, "city": f.city, "pincode": f.pincode}
                row = db.save_typed_address(self._rt.conn, conv.awb, parts, self._rt.clock())
                out = conv.addr_writer.update(conv.case_id, conv.ndr_id, conv.awb, row.id)
                if out.status != "succeeded":
                    db.discard_typed_address(self._rt.conn, conv.awb)
        except TmsError:
            return False
        return out.status == "succeeded"

    # ------------------------------------------------------------------ the customer's own chat link

    def chat_token(self, case_id: str) -> str:
        """A private link token for one conversation: the case id and a keyed signature. Not stored; only
        someone given the link can open the chat, and nothing in it can be guessed from the case id."""
        sig = hmac.new(self._pkey.encode(), f"chat:{case_id}".encode(), hashlib.sha256).hexdigest()[:32]
        return f"{case_id}.{sig}"

    def case_for_token(self, token: str) -> str | None:
        case_id, _, _sig = token.partition(".")
        if not case_id or not hmac.compare_digest(token, self.chat_token(case_id)):
            return None
        return case_id if self._case_exists(case_id) else None

    def chat_thread(self, case_id: str) -> list[dict[str, str]]:
        return db.chat_thread(self._rt.conn, case_id)

    def refresh_delivery(self) -> dict[str, int]:
        """Ask the TMS whether each rescued case's shipment was delivered (needs the live connection, so only
        for conversations still in memory) and record it. Returns how many were checked and delivered."""
        rows = self._rt.conn.execute(
            "SELECT id FROM cases WHERE outcome IN ('reattempt', 'address_update', 'prepaid')"
            " AND delivered_at IS NULL"
        ).fetchall()
        checked = found = 0
        for (cid,) in rows:
            conv = self._rt.conversations.get(cid)
            if conv is None:
                continue
            try:
                status = conv.client.get_shipment(conv.awb).status
            except TmsError:
                continue
            checked += 1
            if status.upper() == "DELIVERED":
                db.set_delivered(self._rt.conn, cid, self._rt.clock())
                found += 1
        return {"checked": checked, "delivered": found}
