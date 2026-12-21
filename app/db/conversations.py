"""Persistence for one conversation: customer, shipment, case, messages, entities, audit trail.

Personal data goes only into pii_ tables. Everything the graph reads back is looked up here by ID.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from app.tms.models import NdrRecord

_LANGS = ("en", "hinglish", "hi", "ta", "te", "kn")
# masker entity type -> entities.type in the schema
_ENTITY_TYPE = {
    "PHONE_NUMBER": "phone", "IN_PINCODE": "pincode", "UPI_ID": "upi", "EMAIL_ADDRESS": "email",
    "URL": "link", "COORDINATES": "address", "ID_NUMBER": "id_number", "PERSON": "name",
    "ADDRESS": "address", "LANDMARK": "landmark",
}  # fmt: skip


def _iso(t: datetime) -> str:
    return t.isoformat()


def phone_hash(key: str, phone: str) -> str:
    digits = "".join(c for c in phone if c.isdigit())[-10:]
    return hmac.new(key.encode(), digits.encode(), hashlib.sha256).hexdigest()


def create_case(conn: sqlite3.Connection, ndr: NdrRecord, pkey: str, now: datetime) -> tuple[str, str, bool]:
    """Store the order and open a case. Returns (case_id, phone_hash, already_existed)."""
    phash = phone_hash(pkey, str(ndr.customer.get("phone", "")))
    row = conn.execute("SELECT id FROM cases WHERE ndr_id = ?", (ndr.ndr_id,)).fetchone()
    if row:
        return row[0], phash, True
    cust = conn.execute("SELECT id FROM pii_customers WHERE phone_hash = ?", (phash,)).fetchone()
    cid = cust[0] if cust else str(uuid.uuid4())
    lang = ndr.preferred_language if ndr.preferred_language in _LANGS else None
    if not cust:
        conn.execute(
            "INSERT INTO pii_customers VALUES (?, ?, ?, ?, ?, ?)",
            (cid, ndr.customer.get("name"), str(ndr.customer.get("phone", "")), phash, lang, _iso(now)),
        )
    conn.execute(
        "INSERT INTO shipments VALUES (?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(awb) DO UPDATE SET cod_amount = excluded.cod_amount, updated_at = excluded.updated_at",
        (ndr.awb, ndr.brand, cid, ndr.payment_mode.lower(), ndr.cod_amount,
         json.dumps(list(ndr.item_names)), _iso(now)),
    )  # fmt: skip
    conn.execute(
        "INSERT OR IGNORE INTO pii_addresses"
        " (id, shipment_awb, version, source, line1, city, pincode, created_at)"
        " VALUES (?, ?, 1, 'tms', ?, ?, ?, ?)",
        (str(uuid.uuid4()), ndr.awb, ndr.address.get("line1"), ndr.address.get("city"),
         ndr.address.get("pincode"), _iso(now)),
    )  # fmt: skip
    conn.execute(
        "INSERT OR IGNORE INTO ndr_events VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            ndr.ndr_id,
            ndr.awb,
            ndr.reason_code,
            ndr.courier_remark,
            ndr.attempt_no,
            ndr.attempted_at,
            _iso(now),
        ),
    )
    case_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO cases (id, ndr_id, state, language, created_at) VALUES (?, ?, 'new', ?, ?)",
        (case_id, ndr.ndr_id, lang, _iso(now)),
    )
    conn.commit()
    return case_id, phash, False


def set_case(conn: sqlite3.Connection, case_id: str, state: str, *, outcome: str | None = None,
             language: str | None = None, resolved_at: datetime | None = None) -> None:  # fmt: skip
    conn.execute(
        "UPDATE cases SET state = ?, outcome = COALESCE(?, outcome), language = COALESCE(?, language),"
        " resolved_at = COALESCE(resolved_at, ?), version = version + 1 WHERE id = ?",
        (state, outcome, language, _iso(resolved_at) if resolved_at else None, case_id),
    )
    conn.commit()


def customer_name(conn: sqlite3.Connection, case_id: str) -> str | None:
    row = conn.execute(
        "SELECT c.name FROM cases k JOIN ndr_events n ON n.ndr_id = k.ndr_id"
        " JOIN shipments s ON s.awb = n.shipment_awb JOIN pii_customers c ON c.id = s.customer_id"
        " WHERE k.id = ?",
        (case_id,),
    ).fetchone()
    return row[0] if row else None


def add_customer_message(conn: sqlite3.Connection, case_id: str, raw: str, retention_days: int,
                         now: datetime) -> str:  # fmt: skip
    mid = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO messages (id, case_id, sender, turn_id, created_at) VALUES (?, ?, 'customer', ?, ?)",
        (mid, case_id, str(uuid.uuid4()), _iso(now)),
    )
    conn.execute(
        "INSERT INTO pii_messages VALUES (?, ?, ?)",
        (mid, raw, _iso(now + timedelta(days=retention_days))),
    )
    conn.commit()
    return mid


def raw_text(conn: sqlite3.Connection, message_id: str) -> str:
    row = conn.execute("SELECT raw_text FROM pii_messages WHERE message_id = ?", (message_id,)).fetchone()
    return str(row[0])


def set_guard_result(conn: sqlite3.Connection, message_id: str, status: str, masked: str | None,
                     block_reason: str | None, language: str | None) -> None:  # fmt: skip
    conn.execute(
        "UPDATE messages SET guard_status = ?, masked_text = ?, block_reason = ?, language = ? WHERE id = ?",
        (status, masked, block_reason, language if language in _LANGS else None, message_id),
    )
    conn.commit()


def add_pii_entities(
    conn: sqlite3.Connection, message_id: str, found: Sequence[tuple[str, str, str]]
) -> None:
    """(masker type, rule id, detector): what was found and why, never the value."""
    for typ, rule, detector in found:
        conn.execute(
            "INSERT INTO entities VALUES (?, ?, ?, 1, NULL, ?, ?, NULL)",
            (str(uuid.uuid4()), message_id, _ENTITY_TYPE[typ], detector, rule),
        )
    conn.commit()


def add_resolved_entities(
    conn: sqlite3.Connection, message_id: str, found: Sequence[tuple[str, str, str]]
) -> None:
    """(type, resolved non-PII value, rule id): date, slot, intent."""
    for typ, value, rule in found:
        conn.execute(
            "INSERT INTO entities VALUES (?, ?, ?, 0, ?, 'rules', ?, NULL)",
            (str(uuid.uuid4()), message_id, typ, value, rule),
        )
    conn.commit()


def add_agent_message(
    conn: sqlite3.Connection, case_id: str, text: str, language: str | None, now: datetime
) -> None:
    conn.execute(
        "INSERT INTO messages (id, case_id, sender, masked_text, guard_status, language, created_at)"
        " VALUES (?, ?, 'agent', ?, 'cleared', ?, ?)",
        (str(uuid.uuid4()), case_id, text, language if language in _LANGS else None, _iso(now)),
    )
    conn.commit()


def audit(conn: sqlite3.Connection, case_id: str, trace_id: str, node: str, decision: str,
          details: dict[str, Any], now: datetime) -> None:  # fmt: skip
    conn.execute(
        "INSERT INTO audit_events (case_id, trace_id, node, decision, safe_details_json, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (case_id, trace_id, node, decision, json.dumps(details, sort_keys=True), _iso(now)),
    )
    conn.commit()


def add_handoff(conn: sqlite3.Connection, case_id: str, reason: str, now: datetime) -> None:
    conn.execute(
        "INSERT INTO handoffs (id, case_id, reason, created_at) VALUES (?, ?, ?, ?)",
        (str(uuid.uuid4()), case_id, reason, _iso(now)),
    )
    conn.commit()


def opted_out(conn: sqlite3.Connection, phash: str) -> bool:
    return conn.execute("SELECT 1 FROM opt_outs WHERE phone_hash = ?", (phash,)).fetchone() is not None


def add_opt_out(conn: sqlite3.Connection, phash: str, case_id: str, now: datetime) -> None:
    conn.execute("INSERT OR IGNORE INTO opt_outs VALUES (?, ?, ?)", (phash, case_id, _iso(now)))
    conn.commit()
