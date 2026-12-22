"""Writing a re-attempt to the TMS without ever double-booking.

The Idempotency-Key is derived from the NDR id, the action, a persisted CHANGE NUMBER and the full
payload (date and slot), excluding the note. The sandbox only deduplicates on that key: a new key
with the same request books again, and the same key replays the old answer (verified by probe).

Why a change number: without it, Tue -> Wed -> Tue would hash the last request to the first key,
the TMS would replay "Tuesday" without changing anything, and we would tell the customer it is done
while the shipment still says Wednesday. With it, the third request is a different action (and goes
to the desk, because only one automatic change is allowed).

Order of events for one write:
  1. replay and rule checks against today's IST date (code checks the rules, hard rule 5)
  2. save the row as `pending` with the ABSOLUTE date, slot and change number, committed, before sending
  3. mark `sent`, send with the key; on success READ THE SHIPMENT and check next_attempt matches
  4. only then mark `succeeded` and let the caller tell the customer
If a response is lost, read the shipment and look for our marker in its timeline; resend (same key)
only if it is not there. If the TMS cannot be read either, the answer is "unknown" and the row is
kept: recover() settles it later. Nothing here mints a second key for the same action.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Literal

from app.agent.resolve.dates import today_ist
from app.agent.rules import DEFAULT_CUTOFFS, Cutoffs, validate_reattempt
from app.db import tms_writes as repo
from app.tms.client import TmsClient
from app.tms.errors import (
    TmsAuthError,
    TmsError,
    TmsNotFound,
    TmsOutcomeUnknown,
    TmsRejected,
)

ACTION = "reattempt"
MAX_AUTOMATIC_CHANGES = 1  # the booking, plus one change the customer confirms; anything more is the desk's
VERIFY_MISMATCH = "VERIFY_MISMATCH"
_NAMESPACE = uuid.UUID("6f1d1c4e-3b1f-4c64-9a52-0d6b7a6f2e11")


def idempotency_key(ndr_id: str, action: str, change_no: int, payload: dict[str, Any]) -> str:
    """Same NDR, action, change number and payload always give the same key. The note is not in it."""
    canonical = json.dumps(
        {"ndr": ndr_id, "action": action, "change": change_no, "payload": payload},
        sort_keys=True,
        separators=(",", ":"),
    )
    return str(uuid.uuid5(_NAMESPACE, canonical))


def marker(key: str) -> str:
    return f"[ref {key[:8]}]"


def note_for(key: str) -> str:
    """Free text the TMS echoes into the timeline: no PII, plus a marker that proves our write landed."""
    return f"customer confirmed in chat {marker(key)}"


@dataclass(frozen=True)
class Outcome:
    """What the caller may tell the customer. Only "succeeded" means the TMS shows the new slot."""

    status: Literal["succeeded", "failed", "unknown", "handoff"]
    reason: str  # "ok", "replayed", "reconciled", a TMS error code, or why it needs the desk
    replayed: bool = False


class RescheduleWriter:
    def __init__(
        self,
        client: TmsClient,
        conn: sqlite3.Connection,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        resend_rounds: int = 2,
        cutoffs: Cutoffs = DEFAULT_CUTOFFS,
    ) -> None:
        self._client, self._conn, self._now, self._rounds = client, conn, now, resend_rounds
        self._cutoffs = cutoffs

    def reschedule(self, case_id: str, ndr_id: str, awb: str, day: date, slot: str) -> Outcome:
        rows = repo.for_case(self._conn, case_id, ACTION)
        done = [r for r in rows if r.status == "succeeded"]
        change_no = len(done)  # persisted: how many automatic bookings have already landed
        key = idempotency_key(ndr_id, ACTION, change_no, {"date": day.isoformat(), "slot": slot})

        if any(r.last_error_code == VERIFY_MISMATCH for r in rows):
            return Outcome("handoff", "tms_state_unclear")  # we cannot trust what the TMS shows: the desk
        same = next((r for r in rows if r.key == key), None)
        if same is not None:  # a replayed confirmation, or a retry after a crash
            if same.status == "succeeded":
                return Outcome("succeeded", "replayed", True)
            if same.status == "failed":
                return Outcome("failed", same.last_error_code or "FAILED", True)
            return self._run(same)
        if done and (done[-1].payload["date"], done[-1].payload["slot"]) == (day.isoformat(), slot):
            return Outcome("succeeded", "replayed", True)  # asked for what is already booked: no write
        if any(r.status in ("pending", "sent") for r in rows):
            return Outcome("unknown", "other_write_unsettled")  # may have landed: never stack another
        if change_no > MAX_AUTOMATIC_CHANGES:
            return Outcome("handoff", "change_limit")
        now = self._now()
        today = today_ist(now)
        if change_no >= 1 and (date.fromisoformat(done[-1].payload["date"]) <= today or day <= today):
            return Outcome("handoff", "same_day_change")  # the courier's run is already planned
        validate_reattempt(day, slot, today, now, self._cutoffs)  # raises RuleViolation; nothing saved
        payload = {"awb": awb, "date": day.isoformat(), "slot": slot, "change_no": change_no}
        return self._run(repo.insert_pending(self._conn, case_id, ACTION, key, payload))

    def recover(self, case_id: str) -> list[Outcome]:
        """Settle this case's writes that were saved but never confirmed (never another case's)."""
        return [self._run(r) for r in repo.unsettled(self._conn, case_id) if r.action == ACTION]

    # ------------------------------------------------------------------ internals

    def _run(self, row: repo.WriteRow) -> Outcome:
        awb, day, slot = row.payload["awb"], date.fromisoformat(row.payload["date"]), row.payload["slot"]
        for attempt in range(self._rounds + 1):
            if attempt > 0 or row.status == "sent":  # a send may already have landed: look first
                landed = self._landed(awb, row.key)
                if landed:
                    return self._finish(row, "reconciled")
                if landed is None:
                    return Outcome("unknown", "cannot_verify")
            repo.mark_sent(self._conn, row.key)
            try:
                self._client.reattempt(awb, day, slot, idempotency_key=row.key, note=note_for(row.key))
            except TmsOutcomeUnknown:
                continue
            except (TmsRejected, TmsAuthError, TmsNotFound) as e:
                code = e.code if isinstance(e, TmsRejected) else type(e).__name__
                repo.mark_failed(self._conn, row.key, code)
                return Outcome("failed", code)
            return self._finish(row, "ok")
        return Outcome("unknown", "no_definite_answer")

    def _finish(self, row: repo.WriteRow, how: str) -> Outcome:
        """The TMS accepted it. Do not trust that: read next_attempt back before calling it done."""
        try:
            shipment = self._client.get_shipment(row.payload["awb"])
        except TmsError:
            return Outcome("unknown", "cannot_verify")  # row stays `sent`; recover() verifies later
        want = (row.payload["date"], row.payload["slot"])
        got = shipment.next_attempt
        if got is None or (got.date.isoformat(), got.slot) != want:
            repo.mark_failed(self._conn, row.key, VERIFY_MISMATCH)
            return Outcome("unknown", "next_attempt_mismatch")
        repo.mark_succeeded(self._conn, row.key)
        return Outcome("succeeded", how)

    def _landed(self, awb: str, key: str) -> bool | None:
        """True if our write is in the shipment's timeline, False if not, None if we cannot tell."""
        try:
            shipment = self._client.get_shipment(awb)
        except TmsError:
            return None
        return any(e.event == "REATTEMPT_SCHEDULED" and marker(key) in e.detail for e in shipment.timeline)


class OptOutWriter:
    """STOP: tell the TMS the customer has opted out, exactly once, and verify it took.

    The local opt_outs row is written by the caller BEFORE this runs, so a customer who said STOP is
    never messaged again even if the TMS is down. This only keeps the TMS in step.
    """

    def __init__(self, client: TmsClient, conn: sqlite3.Connection, *, resend_rounds: int = 2) -> None:
        self._client, self._conn, self._rounds = client, conn, resend_rounds

    def opt_out(self, case_id: str, ndr_id: str, awb: str) -> Outcome:
        key = idempotency_key(ndr_id, "opt_out", 0, {})
        row = repo.get(self._conn, key) or repo.insert_pending(
            self._conn, case_id, "opt_out", key, {"awb": awb}
        )
        if row.status == "succeeded":
            return Outcome("succeeded", "replayed", True)
        return self._run(row)

    def recover(self, case_id: str) -> list[Outcome]:
        return [self._run(r) for r in repo.unsettled(self._conn, case_id) if r.action == "opt_out"]

    def _run(self, row: repo.WriteRow) -> Outcome:
        awb = row.payload["awb"]
        for attempt in range(self._rounds + 1):
            if attempt > 0 or row.status == "sent":
                try:
                    done = self._client.get_shipment(awb).opted_out
                except TmsError:
                    return Outcome("unknown", "cannot_verify")
                if done:
                    repo.mark_succeeded(self._conn, row.key)
                    return Outcome("succeeded", "reconciled")
            repo.mark_sent(self._conn, row.key)
            try:
                opted = self._client.opt_out(awb, idempotency_key=row.key)
            except TmsOutcomeUnknown:
                continue
            except (TmsRejected, TmsAuthError, TmsNotFound) as e:
                code = e.code if isinstance(e, TmsRejected) else type(e).__name__
                repo.mark_failed(self._conn, row.key, code)
                return Outcome("failed", code)
            if not opted:
                repo.mark_failed(self._conn, row.key, VERIFY_MISMATCH)
                return Outcome("unknown", "opt_out_not_shown")
            repo.mark_succeeded(self._conn, row.key)
            return Outcome("succeeded", "ok")
        return Outcome("unknown", "no_definite_answer")
