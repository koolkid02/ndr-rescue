"""Writing a corrected address to the TMS without ever writing it twice.

Same discipline as the re-attempt writer: the row (holding only the AWB and an address id, never the
address itself) is saved before sending; the Idempotency-Key is derived from the NDR id, the action, a
change number and the address id; after the write we read the shipment back and compare the address
field by field. The endpoint takes no note, so a lost response is settled by comparing the shipment's
address with what we meant to write.

Before the first send the pincode is checked with the TMS. One automatic address update per case;
anything further goes to the desk.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from app.agent.ports import PincodeStatus
from app.db import conversations as db
from app.db import tms_writes as repo
from app.tms.client import TmsClient
from app.tms.errors import TmsAuthError, TmsError, TmsNotFound, TmsOutcomeUnknown, TmsRejected
from app.tms.writes import VERIFY_MISMATCH, Outcome, idempotency_key

ACTION = "address"
MAX_AUTOMATIC_ADDRESS_UPDATES = 1


def _same(shipment_address: Any, target: dict[str, str | None]) -> bool:
    return all(
        str(shipment_address.get(k) or "") == str(target.get(k) or "")
        for k in ("line1", "landmark", "city", "pincode")
    )


class AddressWriter:
    def __init__(
        self,
        client: TmsClient,
        conn: sqlite3.Connection,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        resend_rounds: int = 2,
    ) -> None:
        self._client, self._conn, self._now, self._rounds = client, conn, now, resend_rounds

    def update(self, case_id: str, ndr_id: str, awb: str, address_id: str) -> Outcome:
        rows = repo.for_case(self._conn, case_id, ACTION)
        done = [r for r in rows if r.status == "succeeded"]
        if any(r.payload.get("address_id") == address_id for r in done):
            return Outcome("succeeded", "replayed", True)
        change_no = len(done)
        key = idempotency_key(ndr_id, ACTION, change_no, {"address_id": address_id})
        if any(r.last_error_code == VERIFY_MISMATCH for r in rows):
            return Outcome("handoff", "tms_state_unclear")  # we cannot trust what the TMS shows: the desk
        same = next((r for r in rows if r.key == key), None)
        if same is not None:
            if same.status == "failed":
                return Outcome("failed", same.last_error_code or "FAILED", True)
            return self._run(same)
        if any(r.status in ("pending", "sent") for r in rows):
            return Outcome("unknown", "other_write_unsettled")
        if change_no >= MAX_AUTOMATIC_ADDRESS_UPDATES:
            return Outcome("handoff", "address_change_limit")
        payload = {"awb": awb, "address_id": address_id, "change_no": change_no}
        return self._run(repo.insert_pending(self._conn, case_id, ACTION, key, payload))

    def recover(self, case_id: str) -> list[Outcome]:
        return [self._run(r) for r in repo.unsettled(self._conn, case_id) if r.action == ACTION]

    # ------------------------------------------------------------------ internals

    def _target(self, row: repo.WriteRow) -> dict[str, str | None]:
        typed = db.address_by_id(self._conn, row.payload["address_id"])
        return db.effective_address(db.file_address(self._conn, row.payload["awb"]), typed)

    def _run(self, row: repo.WriteRow) -> Outcome:
        awb, target = row.payload["awb"], self._target(row)
        if row.status == "pending":  # never sent yet: check the pincode with the TMS first
            status = self._client.check(target["pincode"] or "")
            if status is PincodeStatus.NOT_SERVICEABLE:
                repo.mark_failed(self._conn, row.key, "NOT_SERVICEABLE")
                return Outcome("failed", "NOT_SERVICEABLE")
            if status is PincodeStatus.UNKNOWN:
                return Outcome("unknown", "pincode_unverified")  # the TMS could not answer: do not guess
        for attempt in range(self._rounds + 1):
            if attempt > 0 or row.status == "sent":
                landed = self._landed(awb, target)
                if landed:
                    return self._finish(row, target, "reconciled")
                if landed is None:
                    return Outcome("unknown", "cannot_verify")
            repo.mark_sent(self._conn, row.key)
            try:
                self._client.update_address(
                    awb, line1=target["line1"] or "", landmark=target["landmark"], city=target["city"],
                    pincode=target["pincode"] or "", idempotency_key=row.key,
                )  # fmt: skip
            except TmsOutcomeUnknown:
                continue
            except (TmsRejected, TmsAuthError, TmsNotFound) as e:
                code = e.code if isinstance(e, TmsRejected) else type(e).__name__
                repo.mark_failed(self._conn, row.key, code)
                return Outcome("failed", code)
            return self._finish(row, target, "ok")
        return Outcome("unknown", "no_definite_answer")

    def _finish(self, row: repo.WriteRow, target: dict[str, str | None], how: str) -> Outcome:
        try:
            shipment = self._client.get_shipment(row.payload["awb"])
        except TmsError:
            return Outcome("unknown", "cannot_verify")
        if not _same(shipment.address, target):
            repo.mark_failed(self._conn, row.key, VERIFY_MISMATCH)
            return Outcome("unknown", "address_mismatch")
        repo.mark_succeeded(self._conn, row.key)
        db.confirm_address(self._conn, row.payload["address_id"], self._now())
        return Outcome("succeeded", how)

    def _landed(self, awb: str, target: dict[str, str | None]) -> bool | None:
        try:
            return _same(self._client.get_shipment(awb).address, target)
        except TmsError:
            return None
