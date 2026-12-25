"""The phone step's rows: at most one call per case (the table says so). No phone number is stored here."""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime

END_STATUSES = ("completed", "no_answer", "busy", "voicemail", "failed", "canceled")


@dataclass(frozen=True)
class CallRow:
    id: str
    case_id: str
    via: str
    status: str
    outcome: str | None
    turns: int
    twilio_call_sid: str | None
    updated_at: str


def _row(r: tuple[object, ...] | None) -> CallRow | None:
    return None if r is None else CallRow(*r)  # type: ignore[arg-type]


COLS = "id, case_id, via, status, outcome, turns, twilio_call_sid, updated_at"


def get(conn: sqlite3.Connection, case_id: str) -> CallRow | None:
    return _row(conn.execute(f"SELECT {COLS} FROM calls WHERE case_id = ?", (case_id,)).fetchone())


def create_pending(conn: sqlite3.Connection, case_id: str, via: str, now: datetime) -> bool:
    """False when the case already has a call (one per case): nothing is added."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO calls (id, case_id, via, status, created_at, updated_at)"
        " VALUES (?, ?, ?, 'pending', ?, ?)",
        (str(uuid.uuid4()), case_id, via, now.isoformat(), now.isoformat()),
    )
    conn.commit()
    return cur.rowcount == 1


def pending(conn: sqlite3.Connection) -> list[str]:
    return [
        r[0] for r in conn.execute("SELECT case_id FROM calls WHERE status = 'pending' ORDER BY created_at")
    ]


def set_status(conn: sqlite3.Connection, case_id: str, status: str, now: datetime,
               sid: str | None = None, outcome: str | None = None) -> None:  # fmt: skip
    conn.execute(
        "UPDATE calls SET status = ?, twilio_call_sid = COALESCE(?, twilio_call_sid),"
        " outcome = COALESCE(?, outcome), updated_at = ?,"
        " secret_hash = CASE WHEN ? IN ('completed','no_answer','busy','voicemail','failed','canceled')"
        " THEN NULL ELSE secret_hash END WHERE case_id = ?",
        (status, sid, outcome, now.isoformat(), status, case_id),
    )
    conn.commit()


def set_secret(conn: sqlite3.Connection, case_id: str, secret_hash: str | None) -> None:
    conn.execute("UPDATE calls SET secret_hash = ? WHERE case_id = ?", (secret_hash, case_id))
    conn.commit()


def secret_hash(conn: sqlite3.Connection, case_id: str) -> tuple[str | None, str | None, str] | None:
    """(hash of the call's secret, Twilio's call id, status) or None. The hash is gone when the call ends."""
    row = conn.execute(
        "SELECT secret_hash, twilio_call_sid, status FROM calls WHERE case_id = ?", (case_id,)
    ).fetchone()
    return None if row is None else (row[0], row[1], str(row[2]))


def restart_demo(conn: sqlite3.Connection, case_id: str, now: datetime) -> None:
    """A demo case may be rung again: its row starts over. (Any other case keeps its single call.)"""
    conn.execute(
        "INSERT INTO calls (id, case_id, via, status, created_at, updated_at)"
        " VALUES (?, ?, 'demo', 'pending', ?, ?)"
        " ON CONFLICT(case_id) DO UPDATE SET via = 'demo', status = 'pending', outcome = NULL, turns = 0,"
        " twilio_call_sid = NULL, secret_hash = NULL, updated_at = excluded.updated_at",
        (str(uuid.uuid4()), case_id, now.isoformat(), now.isoformat()),
    )
    conn.commit()


def awb_of(conn: sqlite3.Connection, case_id: str) -> str | None:
    row = conn.execute(
        "SELECT n.shipment_awb FROM cases k JOIN ndr_events n ON n.ndr_id = k.ndr_id WHERE k.id = ?",
        (case_id,),
    ).fetchone()
    return str(row[0]) if row else None


def next_turn(conn: sqlite3.Connection, case_id: str, now: datetime) -> int:
    conn.execute(
        "UPDATE calls SET turns = turns + 1, updated_at = ? WHERE case_id = ?", (now.isoformat(), case_id)
    )
    conn.commit()
    row = conn.execute("SELECT turns FROM calls WHERE case_id = ?", (case_id,)).fetchone()
    return int(row[0])


def customer_phone(conn: sqlite3.Connection, case_id: str) -> str | None:
    """The number on the order. Read only to place the call: never logged, never put in a row of ours."""
    row = conn.execute(
        "SELECT c.phone FROM cases k JOIN ndr_events n ON n.ndr_id = k.ndr_id"
        " JOIN shipments s ON s.awb = n.shipment_awb JOIN pii_customers c ON c.id = s.customer_id"
        " WHERE k.id = ?",
        (case_id,),
    ).fetchone()
    return str(row[0]) if row and row[0] else None
