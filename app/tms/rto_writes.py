"""Marking a shipment return-to-origin, once, and verifying it.

The sandbox accepts any reason, applies a second key a second time and lets a re-attempt follow an RTO,
so none of that is left to the TMS: one RTO per case, a deterministic key, and the shipment is read back
(status RTO_CONFIRMED) before anything is claimed. The reason is a fixed code, never the customer's words.
"""

from __future__ import annotations

import sqlite3

from app.db import tms_writes as repo
from app.tms.client import TmsClient
from app.tms.errors import TmsAuthError, TmsError, TmsNotFound, TmsOutcomeUnknown, TmsRejected
from app.tms.writes import VERIFY_MISMATCH, Outcome, idempotency_key

ACTION = "rto"
RTO_STATUS = "RTO_CONFIRMED"
REASONS = ("customer_refused", "customer_never_ordered")


class RtoWriter:
    def __init__(self, client: TmsClient, conn: sqlite3.Connection, *, resend_rounds: int = 2) -> None:
        self._client, self._conn, self._rounds = client, conn, resend_rounds

    def mark(self, case_id: str, ndr_id: str, awb: str, reason: str) -> Outcome:
        rows = repo.for_case(self._conn, case_id, ACTION)
        if any(r.status == "succeeded" for r in rows):
            return Outcome("succeeded", "replayed", True)
        if any(r.last_error_code == VERIFY_MISMATCH for r in rows):
            return Outcome("handoff", "tms_state_unclear")
        key = idempotency_key(ndr_id, ACTION, 0, {"reason": reason})
        row = repo.get(self._conn, key) or repo.insert_pending(
            self._conn, case_id, ACTION, key, {"awb": awb, "reason": reason}
        )
        if row.status == "failed":
            return Outcome("failed", row.last_error_code or "FAILED", True)
        return self._run(row)

    def recover(self, case_id: str) -> list[Outcome]:
        return [self._run(r) for r in repo.unsettled(self._conn, case_id) if r.action == ACTION]

    def _shows_rto(self, awb: str) -> bool | None:
        try:
            return self._client.get_shipment(awb).status == RTO_STATUS
        except TmsError:
            return None

    def _run(self, row: repo.WriteRow) -> Outcome:
        awb = row.payload["awb"]
        for attempt in range(self._rounds + 1):
            if attempt > 0 or row.status == "sent":
                shown = self._shows_rto(awb)
                if shown:
                    repo.mark_succeeded(self._conn, row.key)
                    return Outcome("succeeded", "reconciled")
                if shown is None:
                    return Outcome("unknown", "cannot_verify")
            repo.mark_sent(self._conn, row.key)
            try:
                self._client.mark_rto(awb, reason=row.payload["reason"], idempotency_key=row.key)
            except TmsOutcomeUnknown:
                continue
            except (TmsRejected, TmsAuthError, TmsNotFound) as e:
                code = e.code if isinstance(e, TmsRejected) else type(e).__name__
                repo.mark_failed(self._conn, row.key, code)
                return Outcome("failed", code)
            shown = self._shows_rto(awb)
            if shown is None:
                return Outcome("unknown", "cannot_verify")
            if not shown:
                repo.mark_failed(self._conn, row.key, VERIFY_MISMATCH)
                return Outcome("unknown", "rto_not_shown")
            repo.mark_succeeded(self._conn, row.key)
            return Outcome("succeeded", "ok")
        return Outcome("unknown", "no_definite_answer")
