"""Switching a shipment from cash on delivery to prepaid, once, and verifying it.

The TMS sends the payment link; we never ask for a UPI ID or any card detail and never say a payment
happened. One switch per case, a deterministic key saved before sending and reused on every retry, and
the shipment is read back before the customer is told anything. If the shipment does not show its payment
mode at all, a clear 2xx is accepted, but a lost response is not guessed at: it stays "unknown".
"""

from __future__ import annotations

import sqlite3

from app.db import tms_writes as repo
from app.tms.client import TmsClient
from app.tms.errors import TmsAuthError, TmsError, TmsNotFound, TmsOutcomeUnknown, TmsRejected
from app.tms.writes import VERIFY_MISMATCH, Outcome, idempotency_key

ACTION = "payment_mode"
PREPAID = "prepaid"


class PaymentWriter:
    def __init__(self, client: TmsClient, conn: sqlite3.Connection, *, resend_rounds: int = 2) -> None:
        self._client, self._conn, self._rounds = client, conn, resend_rounds

    def switch(self, case_id: str, ndr_id: str, awb: str) -> Outcome:
        rows = repo.for_case(self._conn, case_id, ACTION)
        if any(r.status == "succeeded" for r in rows):
            return Outcome("succeeded", "replayed", True)
        if any(r.last_error_code == VERIFY_MISMATCH for r in rows):
            return Outcome("handoff", "tms_state_unclear")
        key = idempotency_key(ndr_id, ACTION, 0, {"mode": PREPAID})
        row = repo.get(self._conn, key) or repo.insert_pending(
            self._conn, case_id, ACTION, key, {"awb": awb, "mode": PREPAID}
        )
        if row.status == "failed":
            return Outcome("failed", row.last_error_code or "FAILED", True)
        return self._run(row)

    def recover(self, case_id: str) -> list[Outcome]:
        return [self._run(r) for r in repo.unsettled(self._conn, case_id) if r.action == ACTION]

    def _shows_prepaid(self, awb: str) -> bool | None:
        """True or False when the shipment says; None when it cannot be read or does not show the mode."""
        try:
            mode = self._client.get_shipment(awb).payment_mode
        except TmsError:
            return None
        return mode.lower().startswith(PREPAID) if mode else None  # the sandbox says PREPAID_PENDING

    def _run(self, row: repo.WriteRow) -> Outcome:
        awb = row.payload["awb"]
        for attempt in range(self._rounds + 1):
            if attempt > 0 or row.status == "sent":
                seen = self._shows_prepaid(awb)
                if seen:
                    repo.mark_succeeded(self._conn, row.key)
                    return Outcome("succeeded", "reconciled")
                if seen is None:
                    return Outcome("unknown", "cannot_verify")
            repo.mark_sent(self._conn, row.key)
            try:
                self._client.set_prepaid(awb, idempotency_key=row.key)
            except TmsOutcomeUnknown:
                continue
            except (TmsRejected, TmsAuthError, TmsNotFound) as e:
                code = e.code if isinstance(e, TmsRejected) else type(e).__name__
                repo.mark_failed(self._conn, row.key, code)
                return Outcome("failed", code)
            shown = self._shows_prepaid(awb)
            if shown is False:
                repo.mark_failed(self._conn, row.key, VERIFY_MISMATCH)
                return Outcome("unknown", "prepaid_not_shown")
            repo.mark_succeeded(self._conn, row.key)  # shown, or the shipment does not show the mode
            return Outcome("succeeded", "ok")
        return Outcome("unknown", "no_definite_answer")
