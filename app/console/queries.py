"""Read side of the desk console. Everything returned is safe to show: AWB, masked text, rule names.

Customer names, phones, addresses and raw text are in pii_ tables and are never selected here.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from statistics import median
from typing import Any

RESCUED = ("reattempt", "address_update", "prepaid")
_LIST_SQL = """
SELECT k.id, n.shipment_awb, s.brand, n.reason_code, n.attempt_no, k.state, k.outcome, k.language,
       k.created_at, k.resolved_at,
       (SELECT MAX(created_at) FROM messages m WHERE m.case_id = k.id) AS last_at,
       (SELECT reason FROM handoffs h WHERE h.case_id = k.id AND h.closed_at IS NULL
         ORDER BY created_at DESC LIMIT 1) AS handoff_reason,
       (SELECT assigned_to FROM handoffs h WHERE h.case_id = k.id AND h.closed_at IS NULL
         ORDER BY created_at DESC LIMIT 1) AS assigned_to,
       EXISTS(SELECT 1 FROM opt_outs o WHERE o.case_id = k.id) AS opted_out,
       EXISTS(SELECT 1 FROM audit_events a WHERE a.case_id = k.id AND a.node = 'dispute') AS disputed
FROM cases k JOIN ndr_events n ON n.ndr_id = k.ndr_id JOIN shipments s ON s.awb = n.shipment_awb
"""
_COLS = ("case_id", "awb", "brand", "reason_code", "attempt_no", "state", "outcome", "language",
         "created_at", "resolved_at", "last_at", "handoff_reason", "assigned_to", "opted_out",
         "disputed")  # fmt: skip


def list_cases(conn: sqlite3.Connection, *, state: str | None = None, reason: str | None = None,
               language: str | None = None, outcome: str | None = None, needs_desk: bool = False,
               disputed: bool = False,
               q: str | None = None, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:  # fmt: skip
    where: list[str] = []
    args: list[Any] = []
    for sql, value in (("k.state = ?", state), ("n.reason_code = ?", reason),
                       ("k.language = ?", language), ("k.outcome = ?", outcome)):  # fmt: skip
        if value:
            where.append(sql)
            args.append(value)
    if needs_desk:
        where.append("k.state = 'handoff'")
    if disputed:  # the customer said the recorded attempt did not happen that way
        where.append("EXISTS(SELECT 1 FROM audit_events a WHERE a.case_id = k.id AND a.node = 'dispute')")
    if q:
        where.append("(n.shipment_awb LIKE ? OR k.id LIKE ?)")
        args += [f"%{q}%", f"%{q}%"]
    sql = _LIST_SQL + (" WHERE " + " AND ".join(where) if where else "")
    sql += " ORDER BY COALESCE(last_at, k.created_at) DESC LIMIT ? OFFSET ?"
    rows = conn.execute(sql, (*args, min(limit, 500), max(offset, 0))).fetchall()
    return [_case(r) for r in rows]


def _case(row: Any) -> dict[str, Any]:
    case = dict(zip(_COLS, row, strict=True))
    case["opted_out"] = bool(case["opted_out"])
    case["disputed"] = bool(case["disputed"])
    case["demo"] = str(case["awb"]).startswith("DEMO")  # a clearly labelled sample (see app.demo.tms)
    return case


def case_summary(conn: sqlite3.Connection, case_id: str) -> dict[str, Any] | None:
    row = conn.execute(_LIST_SQL + " WHERE k.id = ?", (case_id,)).fetchone()
    return _case(row) if row else None


def messages(conn: sqlite3.Connection, case_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT sender, masked_text, guard_status, block_reason, language, created_at FROM messages"
        " WHERE case_id = ? ORDER BY created_at, rowid",
        (case_id,),
    ).fetchall()
    return [
        {
            "sender": r[0],
            "text": r[1],
            "guard_status": r[2],
            "block_reason": r[3],
            "language": r[4],
            "at": r[5],
        }
        for r in rows
    ]


def timeline(conn: sqlite3.Connection, case_id: str) -> list[dict[str, Any]]:
    """Every event of the case in time order: agent steps, TMS writes and handoffs."""
    events: list[dict[str, Any]] = []
    for node, decision, details, at in conn.execute(
        "SELECT node, decision, safe_details_json, created_at FROM audit_events WHERE case_id = ?", (case_id,)
    ):
        events.append({"at": at, "kind": node, "what": decision, "details": json.loads(details or "{}")})
    for action, status, attempts, err, key, at in conn.execute(
        "SELECT action, status, attempts, last_error_code, idempotency_key, created_at FROM tms_writes"
        " WHERE case_id = ?", (case_id,)
    ):  # fmt: skip
        events.append({"at": at, "kind": "tms_write", "what": f"{action}: {status}",
                       "details": {"attempts": attempts, "error": err, "key": key[:8]}})  # fmt: skip
    for reason, assigned, at, closed in conn.execute(
        "SELECT reason, assigned_to, created_at, closed_at FROM handoffs WHERE case_id = ?", (case_id,)
    ):
        events.append({"at": at, "kind": "handoff", "what": reason, "details": {"assigned_to": assigned}})
        if closed:
            events.append({"at": closed, "kind": "handoff", "what": "closed", "details": {}})
    return sorted(events, key=lambda e: e["at"])


def _minutes(a: str, b: str) -> float:
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 60


# an outcome counts as a rescue only with a succeeded TMS write of this kind behind it
_ACTION_FOR = {"reattempt": "reattempt", "address_update": "address", "prepaid": "payment_mode"}


def metrics(
    conn: sqlite3.Connection,
    *,
    saving: tuple[int, int] = (150, 200),
    cost_target: float = 10.0,
    include_demo: bool = False,
) -> dict[str, Any]:
    """contacted: cases we sent a first message to. rescued: ended in a re-attempt, address fix or prepaid AND
    the TMS confirmed that write. Savings are an estimate (a range per rescue) minus the running cost."""
    rows = conn.execute(
        "SELECT k.state, k.outcome, n.reason_code, k.created_at, k.resolved_at, k.delivered_at,"
        " (SELECT group_concat(DISTINCT w.action) FROM tms_writes w"
        "   WHERE w.case_id = k.id AND w.status = 'succeeded'),"
        " (SELECT COUNT(*) FROM handoffs h WHERE h.case_id = k.id)"
        " FROM cases k JOIN ndr_events n ON n.ndr_id = k.ndr_id WHERE k.state <> 'new'"
        + ("" if include_demo else " AND n.shipment_awb NOT LIKE 'DEMO%'")
    ).fetchall()
    opted_out = conn.execute(
        "SELECT COUNT(*) FROM opt_outs o JOIN cases k ON k.id = o.case_id"
        " JOIN ndr_events n ON n.ndr_id = k.ndr_id"
        + ("" if include_demo else " WHERE n.shipment_awb NOT LIKE 'DEMO%'")
    ).fetchone()[0]
    disputes = conn.execute(
        "SELECT COUNT(DISTINCT a.case_id) FROM audit_events a JOIN cases k ON k.id = a.case_id"
        " JOIN ndr_events n ON n.ndr_id = k.ndr_id WHERE a.node = 'dispute'"
        + ("" if include_demo else " AND n.shipment_awb NOT LIKE 'DEMO%'")
    ).fetchone()[0]
    demo_cases = conn.execute("SELECT COUNT(*) FROM ndr_events WHERE shipment_awb LIKE 'DEMO%'").fetchone()[0]
    cost_inr = round(
        (conn.execute("SELECT COALESCE(SUM(cost_paise), 0) FROM llm_calls").fetchone()[0] or 0) / 100, 2
    )

    def confirmed(r: Any) -> bool:
        return r[1] in _ACTION_FOR and _ACTION_FOR[r[1]] in (r[6] or "").split(",")

    contacted = len(rows)
    rescued = [r for r in rows if confirmed(r)]
    unconfirmed = sum(1 for r in rows if r[1] in RESCUED and not confirmed(r))
    delivered = [r for r in rescued if r[5]]
    times = sorted(_minutes(r[3], r[4]) for r in rescued if r[4])
    resolved = [r for r in rows if r[0] == "resolved"]
    by_outcome: dict[str, int] = {}
    by_reason: dict[str, dict[str, Any]] = {}
    for r in rows:
        by_outcome[r[1] or "open"] = by_outcome.get(r[1] or "open", 0) + 1
        b = by_reason.setdefault(r[2], {"contacted": 0, "rescued": 0})
        b["contacted"] += 1
        b["rescued"] += confirmed(r)
    for b in by_reason.values():
        b["rescued_pct"] = round(100 * b["rescued"] / b["contacted"], 1)
    lo, hi = saving

    def worth(n: int) -> dict[str, Any]:
        return {
            "count": n,
            "low": round(n * lo - (cost_inr if n else 0), 2),
            "high": round(n * hi - (cost_inr if n else 0), 2),
        }  # noqa: E501

    return {
        "contacted": contacted,
        "demo_cases": demo_cases,  # samples from the demo button: left out unless include_demo is set
        "resolved": len(resolved),
        "rescued": len(rescued),
        "rescued_pct": round(100 * len(rescued) / contacted, 1) if contacted else None,
        "unconfirmed_outcomes": unconfirmed,
        "with_desk": sum(1 for r in rows if r[0] == "handoff"),
        "disputes": disputes,  # customers who dispute the attempt ("I was home", "nobody came")
        "opted_out": opted_out,  # customers who sent STOP, counted apart: a booked rescue stays a rescue
        "rto": by_outcome.get("rto", 0),
        "minutes_to_resolve": {
            "median": round(median(times), 1) if times else None,
            "p90": round(times[int(0.9 * (len(times) - 1))], 1) if times else None,
            "n": len(times),
        },
        "solved_without_desk_pct": (
            round(100 * sum(1 for r in resolved if not r[7]) / len(resolved), 1) if resolved else None
        ),
        "savings": {
            "per_rescue_inr": [lo, hi],
            "running_cost_inr": cost_inr,
            "booked": worth(len(rescued)),
            "delivered": worth(len(delivered)),
        },
        "cost_per_rescue_inr": round(cost_inr / len(rescued), 2) if rescued else None,
        "cost_target_inr": cost_target,
        "within_cost_target": (cost_inr / len(rescued) <= cost_target) if rescued else None,
        "by_outcome": by_outcome,
        "by_reason": by_reason,
    }
