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
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from app.tms.models import NdrRecord

_LANGS = ("en", "hinglish", "hi", "ta", "te", "kn")
# masker entity type -> entities.type in the schema
_ENTITY_TYPE = {
    "PHONE_NUMBER": "phone", "IN_PINCODE": "pincode", "UPI_ID": "upi", "EMAIL_ADDRESS": "email",
    "URL": "link", "COORDINATES": "address", "ID_NUMBER": "id_number", "PERSON": "name",
    "ADDRESS": "address", "LANDMARK": "landmark",
    "PLACE": "address", "OTP": "id_number",  # no new schema values: a place is address, a code is an id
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
                         now: datetime, provider_message_id: str | None = None) -> str:  # fmt: skip
    """Raises sqlite3.IntegrityError if `provider_message_id` was already stored (a duplicate delivery)."""
    mid = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO messages (id, case_id, sender, provider_message_id, turn_id, created_at)"
        " VALUES (?, ?, 'customer', ?, ?, ?)",
        (mid, case_id, provider_message_id, str(uuid.uuid4()), _iso(now)),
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


def add_agent_message(conn: sqlite3.Connection, case_id: str, text: str, language: str | None, now: datetime,
                      rendered: str | None = None) -> None:  # fmt: skip
    """`text` is the template (placeholders like {address} unfilled) and is what the trail keeps. If the
    sent message held personal data, `rendered` is stored in the PII table only."""
    mid = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO messages (id, case_id, sender, masked_text, guard_status, language, created_at)"
        " VALUES (?, ?, 'agent', ?, 'cleared', ?, ?)",
        (mid, case_id, text, language if language in _LANGS else None, _iso(now)),
    )
    if rendered is not None and rendered != text:
        conn.execute(
            "INSERT INTO pii_messages VALUES (?, ?, ?)", (mid, rendered, _iso(now + timedelta(days=30)))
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


def case_opted_out(conn: sqlite3.Connection, case_id: str) -> bool:
    """Whether this case's customer has opted out, from the database alone (works after a restart)."""
    return (
        conn.execute(
            "SELECT 1 FROM opt_outs o WHERE o.case_id = ? OR o.phone_hash = ("
            " SELECT c.phone_hash FROM cases k JOIN ndr_events n ON n.ndr_id = k.ndr_id"
            " JOIN shipments s ON s.awb = n.shipment_awb JOIN pii_customers c ON c.id = s.customer_id"
            " WHERE k.id = ?)",
            (case_id, case_id),
        ).fetchone()
        is not None
    )


_RESCUES = ("reattempt", "address_update", "prepaid")


def keeps_rescue(conn: sqlite3.Connection, case_id: str) -> bool:
    """A rescue was recorded and a TMS write behind it succeeded: a later STOP must not erase it."""
    row = conn.execute("SELECT outcome FROM cases WHERE id = ?", (case_id,)).fetchone()
    return bool(row and row[0] in _RESCUES)


def add_opt_out(conn: sqlite3.Connection, phash: str, case_id: str, now: datetime) -> None:
    conn.execute("INSERT OR IGNORE INTO opt_outs VALUES (?, ?, ?)", (phash, case_id, _iso(now)))
    conn.commit()


# ---------------------------------------------------------------------- addresses (all PII)


@dataclass(frozen=True)
class AddressRow:
    """One version of an address. Values are hidden from repr so a log line cannot leak them."""

    id: str
    version: int
    source: str
    line1: str | None = field(repr=False, default=None)
    landmark: str | None = field(repr=False, default=None)
    city: str | None = field(repr=False, default=None)
    pincode: str | None = field(repr=False, default=None)
    confirmed: bool = False


def _addr(r: tuple[Any, ...]) -> AddressRow:
    return AddressRow(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7] is not None)


_ADDR_COLS = "id, version, source, line1, landmark, city, pincode, confirmed_at"


def file_address(conn: sqlite3.Connection, awb: str) -> AddressRow | None:
    r = conn.execute(
        f"SELECT {_ADDR_COLS} FROM pii_addresses"
        " WHERE shipment_awb = ? AND source = 'tms' ORDER BY version LIMIT 1",
        (awb,),
    ).fetchone()
    return _addr(r) if r else None


def open_typed_address(conn: sqlite3.Connection, awb: str) -> AddressRow | None:
    """The address the customer is typing now: the latest typed version that is not yet confirmed."""
    r = conn.execute(
        f"SELECT {_ADDR_COLS} FROM pii_addresses WHERE shipment_awb = ? AND source = 'typed'"
        " AND confirmed_at IS NULL ORDER BY version DESC LIMIT 1",
        (awb,),
    ).fetchone()
    return _addr(r) if r else None


def save_typed_address(
    conn: sqlite3.Connection, awb: str, parts: dict[str, str | None], now: datetime
) -> AddressRow:
    """Merge what was just typed into the open typed version (or start a new one). Typed values win."""
    cur = open_typed_address(conn, awb)
    if cur is None:
        version = conn.execute(
            "SELECT COALESCE(MAX(version), 0) + 1 FROM pii_addresses WHERE shipment_awb = ?", (awb,)
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO pii_addresses (id, shipment_awb, version, source, created_at)"
            " VALUES (?, ?, ?, 'typed', ?)",
            (str(uuid.uuid4()), awb, version, _iso(now)),
        )
        cur = open_typed_address(conn, awb)
        assert cur is not None
    merged = {k: parts.get(k) or getattr(cur, k) for k in ("line1", "landmark", "city", "pincode")}
    conn.execute(
        "UPDATE pii_addresses SET line1 = ?, landmark = ?, city = ?, pincode = ? WHERE id = ?",
        (merged["line1"], merged["landmark"], merged["city"], merged["pincode"], cur.id),
    )
    conn.commit()
    row = open_typed_address(conn, awb)
    assert row is not None
    return row


def discard_typed_address(conn: sqlite3.Connection, awb: str) -> None:
    conn.execute(
        "DELETE FROM pii_addresses WHERE shipment_awb = ? AND source = 'typed' AND confirmed_at IS NULL",
        (awb,),
    )
    conn.commit()


def address_by_id(conn: sqlite3.Connection, address_id: str) -> AddressRow:
    return _addr(
        conn.execute(f"SELECT {_ADDR_COLS} FROM pii_addresses WHERE id = ?", (address_id,)).fetchone()
    )


def confirm_address(conn: sqlite3.Connection, address_id: str, now: datetime) -> None:
    conn.execute("UPDATE pii_addresses SET confirmed_at = ? WHERE id = ?", (_iso(now), address_id))
    conn.commit()


def effective_address(file: AddressRow | None, typed: AddressRow | None) -> dict[str, str | None]:
    """What would be written: the address on file with anything typed laid over it."""
    base = {k: getattr(file, k, None) if file else None for k in ("line1", "landmark", "city", "pincode")}
    for k in base:
        if typed is not None and getattr(typed, k):
            base[k] = getattr(typed, k)
    return base


def format_address(parts: dict[str, str | None]) -> str:
    return ", ".join(
        p for p in (parts.get("line1"), parts.get("landmark"), parts.get("city"), parts.get("pincode")) if p
    )


def clear_typed_pincode(conn: sqlite3.Connection, awb: str) -> None:
    conn.execute(
        "UPDATE pii_addresses SET pincode = NULL"
        " WHERE shipment_awb = ? AND source = 'typed' AND confirmed_at IS NULL",
        (awb,),
    )
    conn.commit()


def _call_status(res: Any) -> str:
    extra = ":".join(str(x) for x in (res.http_status or "", res.detail) if x != "")
    return f"{res.status}:{extra}" if extra else str(res.status)  # e.g. error:429:RESOURCE_EXHAUSTED


def add_llm_call(
    conn: sqlite3.Connection, case_id: str, trace_id: str, node: str, res: Any, now: datetime
) -> None:
    """One row per model call: tokens, cost in paise, latency, status. Never the text."""
    conn.execute(
        "INSERT INTO llm_calls VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (str(uuid.uuid4()), case_id, trace_id, node, res.model or "none", res.input_tokens, res.output_tokens,
         res.cost_paise, res.latency_ms, _call_status(res), _iso(now), res.prompt_version or None),
    )  # fmt: skip
    conn.commit()


# ---------------------------------------------------------------------- desk (console) actions


def claim_handoff(conn: sqlite3.Connection, case_id: str, desk: str, now: datetime) -> bool:
    """Assign the open handoff to a desk user, opening one if needed. False if someone else holds it."""
    row = conn.execute(
        "SELECT id, assigned_to FROM handoffs WHERE case_id = ? AND closed_at IS NULL"
        " ORDER BY created_at DESC",
        (case_id,),
    ).fetchone()
    if row is None:
        add_handoff(conn, case_id, "desk_takeover", now)
        row = conn.execute(
            "SELECT id, assigned_to FROM handoffs WHERE case_id = ? AND closed_at IS NULL", (case_id,)
        ).fetchone()
    if row[1] not in (None, desk):
        return False
    conn.execute("UPDATE handoffs SET assigned_to = ? WHERE id = ?", (desk, row[0]))
    conn.commit()
    return True


def add_desk_message(conn: sqlite3.Connection, case_id: str, masked: str | None, block_reason: str | None,
                     now: datetime, raw: str | None = None) -> None:  # fmt: skip
    """A desk reply. The trail and the console keep only the masked text; a blocked one keeps no text at all.
    `raw` (a cleared reply) goes to the PII table only, for the customer's own chat page."""
    mid = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO messages (id, case_id, sender, masked_text, guard_status, block_reason, created_at)"
        " VALUES (?, ?, 'desk', ?, ?, ?, ?)",
        (mid, case_id, masked, "cleared" if masked is not None else "blocked", block_reason, _iso(now)),
    )  # fmt: skip
    if raw is not None and masked is not None:
        conn.execute("INSERT INTO pii_messages VALUES (?, ?, ?)", (mid, raw, _iso(now + timedelta(days=30))))
    conn.commit()


def chat_thread(conn: sqlite3.Connection, case_id: str) -> list[dict[str, str]]:
    """The conversation as the customer sees it (their own words and the addresses shown to them)."""
    rows = conn.execute(
        "SELECT m.id, m.sender, m.masked_text, p.raw_text, m.guard_status, m.created_at FROM messages m"
        " LEFT JOIN pii_messages p ON p.message_id = m.id WHERE m.case_id = ? ORDER BY m.created_at, m.rowid",
        (case_id,),
    ).fetchall()
    out: list[dict[str, str]] = []
    for mid, sender, masked, raw, status, at in rows:
        text = raw if raw is not None else masked
        if text is None or (sender == "desk" and status != "cleared"):
            continue
        out.append({"id": mid, "from": "you" if sender == "customer" else sender, "text": text, "at": at})
    return out


def close_handoffs(conn: sqlite3.Connection, case_id: str, now: datetime) -> None:
    conn.execute(
        "UPDATE handoffs SET closed_at = ? WHERE case_id = ? AND closed_at IS NULL", (_iso(now), case_id)
    )
    conn.commit()


def set_delivered(conn: sqlite3.Connection, case_id: str, now: datetime) -> None:
    conn.execute(
        "UPDATE cases SET delivered_at = ? WHERE id = ? AND delivered_at IS NULL", (_iso(now), case_id)
    )
    conn.commit()


def link_channel(conn: sqlite3.Connection, phone: str, case_id: str, now: datetime) -> None:
    conn.execute(
        "INSERT INTO pii_channel_links VALUES (?, 'whatsapp', ?, ?)"
        " ON CONFLICT(phone) DO UPDATE SET case_id = excluded.case_id, created_at = excluded.created_at",
        (phone, case_id, _iso(now)),
    )
    conn.commit()


def channel_count(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM pii_channel_links").fetchone()[0])


def channel_case(conn: sqlite3.Connection, phone: str) -> str | None:
    row = conn.execute("SELECT case_id FROM pii_channel_links WHERE phone = ?", (phone,)).fetchone()
    return str(row[0]) if row else None


def channel_phone(conn: sqlite3.Connection, case_id: str) -> str | None:
    row = conn.execute(
        "SELECT phone FROM pii_channel_links WHERE case_id = ? ORDER BY created_at DESC LIMIT 1", (case_id,)
    ).fetchone()
    return str(row[0]) if row else None


def last_message_times(conn: sqlite3.Connection, case_id: str) -> dict[str, datetime]:
    """When each side last wrote in this case: {"agent": t, "customer": t, "desk": t} (those who did)."""
    rows = conn.execute(
        "SELECT sender, MAX(created_at) FROM messages WHERE case_id = ? GROUP BY sender", (case_id,)
    ).fetchall()
    return {sender: datetime.fromisoformat(at) for sender, at in rows}


def has_open_handoff(conn: sqlite3.Connection, case_id: str) -> bool:
    return (
        conn.execute("SELECT 1 FROM handoffs WHERE case_id = ? AND closed_at IS NULL", (case_id,)).fetchone()
        is not None
    )


def mark_reminded(conn: sqlite3.Connection, case_id: str, desk_due: datetime) -> None:
    """The one reminder was sent: count it (never a second) and note when the desk is due to be told."""
    conn.execute(
        "UPDATE cases SET reminder_count = 1, next_action_at = ?, version = version + 1 WHERE id = ?",
        (_iso(desk_due), case_id),
    )
    conn.commit()


def case_exists_for_ndr(conn: sqlite3.Connection, ndr_id: str) -> bool:
    return conn.execute("SELECT 1 FROM cases WHERE ndr_id = ?", (ndr_id,)).fetchone() is not None


@dataclass(frozen=True)
class OrderFacts:
    """What we hold about the order and may tell the customer. The address is only its city and pincode."""

    reason_code: str
    attempt_no: int
    attempted_at: str
    payment_mode: str
    cod_amount: int | None
    items: tuple[tuple[str, int], ...]  # (name, quantity)
    city: str
    pincode: str


def order_facts(conn: sqlite3.Connection, case_id: str) -> OrderFacts | None:
    row = conn.execute(
        "SELECT n.reason_code, n.attempt_no, n.attempted_at, s.payment_mode, s.cod_amount, s.items_json,"
        " s.awb"
        " FROM cases k JOIN ndr_events n ON n.ndr_id = k.ndr_id JOIN shipments s ON s.awb = n.shipment_awb"
        " WHERE k.id = ?",
        (case_id,),
    ).fetchone()
    if row is None:
        return None
    try:
        raw_items = json.loads(row[5] or "[]")
    except ValueError:
        raw_items = []
    items = tuple(
        (
            str(i.get("name", "")) if isinstance(i, dict) else str(i),
            int(i.get("qty", 1) or 1) if isinstance(i, dict) else 1,
        )
        for i in raw_items
        if (isinstance(i, dict) and i.get("name")) or (isinstance(i, str) and i)
    )
    addr = (
        conn.execute(
            "SELECT city, pincode FROM pii_addresses WHERE shipment_awb = ? AND confirmed_at IS NOT NULL"
            " ORDER BY version DESC LIMIT 1",
            (row[6],),
        ).fetchone()
        or conn.execute(
            "SELECT city, pincode FROM pii_addresses WHERE shipment_awb = ? AND source = 'tms'"
            " ORDER BY version LIMIT 1",
            (row[6],),
        ).fetchone()
    )
    return OrderFacts(
        str(row[0]), int(row[1]), str(row[2]), str(row[3] or ""), row[4], items,
        str(addr[0] or "") if addr else "", str(addr[1] or "") if addr else "",
    )  # fmt: skip
