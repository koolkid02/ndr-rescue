"""Starts conversations and runs one customer message at a time through the graph."""

from __future__ import annotations

import logging
import secrets
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from app.agent.address_flow import DEFAULT_NEEDS, needs_from_remark
from app.agent.conversation import Conversation
from app.agent.graph import Runtime, TurnState, build_graph, compose, handoff, perform_opt_out
from app.agent.resolve.intent import detect_opt_out
from app.config import Settings
from app.db import conversations as db
from app.llm.intent import IntentClassifier
from app.messages.templates import render
from app.privacy.scripts import Lang
from app.tms.address_writes import AddressWriter
from app.tms.client import HttpTmsClient
from app.tms.errors import TmsError, TmsNotFound
from app.tms.models import Transport
from app.tms.ratelimit import RateLimiter
from app.tms.rto_writes import RtoWriter
from app.tms.writes import OptOutWriter, RescheduleWriter

log = logging.getLogger("ndr.service")

_OPENINGS = {
    "CUSTOMER_NOT_REACHABLE": "open_reach",
    "FUTURE_DELIVERY_REQUESTED": "open_future",
    "ADDRESS_ISSUE": "open_address",
    "CUSTOMER_REFUSED": "open_refused",
}
_KNOWN_LANGS = ("en", "hinglish", "hi", "ta", "te", "kn")


class NdrNotFound(Exception):
    """The TMS has no open NDR for that AWB."""


class ConversationNotFound(Exception):
    pass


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
    ) -> None:
        self._settings, self._transport_factory, self._sleep = settings, transport_factory, sleep
        self._pkey = settings.phone_hash_key or secrets.token_hex(16)
        self._lock = threading.RLock()
        self._limiters: dict[str, RateLimiter] = {}  # per TMS key, in memory only
        self._rt = Runtime(conn, clock, settings.raw_retention_days, classifier=classifier)
        self._graph = build_graph(self._rt)
        self._by_ndr: dict[str, str] = {}

    def _client_for(self, api_key: str) -> HttpTmsClient:
        limiter = self._limiters.setdefault(api_key, RateLimiter(sleep=self._sleep))
        return HttpTmsClient(self._transport_factory(), api_key, limiter=limiter, sleep=self._sleep)

    # ------------------------------------------------------------------ first message

    def start(self, awb: str, api_key: str) -> tuple[str, list[str]]:
        with self._lock:
            client = self._client_for(api_key)
            ndr = client.get_ndr(awb)  # raises TmsAuthError / TmsUnavailable for the caller to map
            if ndr is None:
                raise NdrNotFound
            conn, now = self._rt.conn, self._rt.clock()
            case_id, phash, existed = db.create_case(conn, ndr, self._pkey, now)
            known = self._rt.conversations.get(case_id)
            if existed and known is not None:  # the same NDR again: same conversation, fresh key
                known.api_key, known.client = api_key, client
                known.writer = RescheduleWriter(client, conn, now=self._rt.clock)
                known.optout = OptOutWriter(client, conn)
                known.addr_writer = AddressWriter(client, conn, now=self._rt.clock)
                known.rto_writer = RtoWriter(client, conn)
                return case_id, self._opening(known) if known.stage == "asking" else []

            lang: Lang | None = ndr.preferred_language if ndr.preferred_language in _KNOWN_LANGS else None  # type: ignore[assignment]
            conv = Conversation(
                id=case_id, case_id=case_id, ndr_id=ndr.ndr_id, awb=ndr.awb, brand=ndr.brand,
                item=ndr.item_names[0] if ndr.item_names else "order", reason_code=ndr.reason_code,
                phone_hash=phash, api_key=api_key, client=client,
                writer=RescheduleWriter(client, conn, now=self._rt.clock),
                optout=OptOutWriter(client, conn), language=lang, amount=ndr.cod_amount or 0,
                addr_writer=AddressWriter(client, conn, now=self._rt.clock),
                rto_writer=RtoWriter(client, conn),
            )  # fmt: skip
            if ndr.reason_code == "ADDRESS_ISSUE":  # confirm the address on file before booking
                conv.address_ok, conv.addr_stage = False, "confirm_file"
                conv.needs = needs_from_remark(ndr.courier_remark)
            else:
                conv.needs = frozenset(DEFAULT_NEEDS)
            self._rt.conversations[case_id] = conv
            if db.opted_out(conn, phash) or self._shipment_opted_out(client, ndr.awb):
                db.add_opt_out(conn, phash, case_id, now)
                conv.stage = "opted_out"
                db.set_case(conn, case_id, "closed", outcome="opt_out")
                return case_id, []  # checked before every send: never message an opted-out customer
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

    def handle(self, conversation_id: str, text: str) -> list[str]:
        with self._lock:
            conv = self._rt.conversations.get(conversation_id)
            if conv is None:
                raise ConversationNotFound
            if not text.strip():
                return []  # empty noise: no reply, no work
            retention = self._settings.raw_retention_days
            mid = db.add_customer_message(self._rt.conn, conv.case_id, text, retention, self._rt.clock())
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
            return replies

    def recover(self) -> None:
        """After a restart: settle writes that were saved but never confirmed."""
        with self._lock:
            for conv in self._rt.conversations.values():
                conv.writer.recover()
                conv.optout.recover()
                conv.addr_writer.recover()
                conv.rto_writer.recover()
