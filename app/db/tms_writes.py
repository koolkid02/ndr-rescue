"""Write-ahead log for TMS writes (the tms_writes table).

A row is saved as `pending` BEFORE anything is sent, then `sent`, then `succeeded` or `failed`.
Each state change is committed at once, so a crash at any point leaves a row that recovery can
settle with the same Idempotency-Key. Payloads hold no PII: the AWB, an absolute date and a slot.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any


@dataclass(frozen=True)
class WriteRow:
    id: str
    case_id: str
    action: str
    key: str
    payload: dict[str, Any]
    status: str  # pending, sent, succeeded, failed
    attempts: int
    last_error_code: str | None


_COLS = "id, case_id, action, idempotency_key, safe_payload_json, status, attempts, last_error_code"


def _row(r: tuple[Any, ...]) -> WriteRow:
    return WriteRow(r[0], r[1], r[2], r[3], json.loads(r[4]), r[5], r[6], r[7])


def _now() -> str:
    return datetime.now(UTC).isoformat()


def insert_pending(
    conn: sqlite3.Connection, case_id: str, action: str, key: str, payload: dict[str, Any]
) -> WriteRow:
    conn.execute(
        "INSERT OR IGNORE INTO tms_writes"
        " (id, case_id, action, idempotency_key, safe_payload_json, status, created_at)"
        " VALUES (?, ?, ?, ?, ?, 'pending', ?)",
        (str(uuid.uuid4()), case_id, action, key, json.dumps(payload, sort_keys=True), _now()),
    )
    conn.commit()
    row = get(conn, key)
    assert row is not None
    return row


def get(conn: sqlite3.Connection, key: str) -> WriteRow | None:
    r = conn.execute(f"SELECT {_COLS} FROM tms_writes WHERE idempotency_key = ?", (key,)).fetchone()
    return _row(r) if r else None


def for_case(conn: sqlite3.Connection, case_id: str, action: str) -> list[WriteRow]:
    rows = conn.execute(
        f"SELECT {_COLS} FROM tms_writes WHERE case_id = ? AND action = ? ORDER BY created_at",
        (case_id, action),
    )
    return [_row(r) for r in rows]


def unsettled(conn: sqlite3.Connection, case_id: str) -> list[WriteRow]:
    """Writes of ONE case that were saved but never confirmed. Never another case's: each case settles
    with its own client and its own TMS key."""
    rows = conn.execute(
        f"SELECT {_COLS} FROM tms_writes WHERE case_id = ? AND status IN ('pending', 'sent')"
        " ORDER BY created_at",
        (case_id,),
    )
    return [_row(r) for r in rows]


def mark_sent(conn: sqlite3.Connection, key: str) -> None:
    conn.execute(
        "UPDATE tms_writes SET status = 'sent', attempts = attempts + 1 WHERE idempotency_key = ?", (key,)
    )
    conn.commit()


def mark_succeeded(conn: sqlite3.Connection, key: str) -> None:
    conn.execute(
        "UPDATE tms_writes SET status = 'succeeded', last_error_code = NULL WHERE idempotency_key = ?", (key,)
    )
    conn.commit()


def mark_failed(conn: sqlite3.Connection, key: str, code: str) -> None:
    conn.execute(
        "UPDATE tms_writes SET status = 'failed', last_error_code = ? WHERE idempotency_key = ?", (code, key)
    )
    conn.commit()
