"""The AI health tab: live numbers from the database, and test scores from the committed history file.

Everything here is a count, a rate, a time or a rupee amount. No message text is read, so none can be shown.

Definitions, so the arithmetic can be checked by hand:
  turn              one customer message the guard looked at (an audit "guard" event) in the window.
  model call        one llm_calls row: the model was wanted. Of these, an *attempt* really called the model
                    (ok, timeout, error, invalid, low_confidence); circuit_open and skipped (our own rate
                    limit) never left the building.
  handled by rules  turns - turns that had at least one attempt, as a share of turns.
  failure rate      model calls that gave no usable answer (anything but ok) / model calls, and per type.
  speed             median and nearest-rank p95 of the latency of attempts only (rank = ceil(p/100 * n)).
  cost              the sum of cost_paise over the window, in rupees.
  rejected replies  audit "reply / policy" events whose details carry a rejection code.
Real cases only unless asked: a demo case (AWB starting DEMO) is left out by default.
"""

from __future__ import annotations

import json
import math
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Any

HISTORY = Path(__file__).resolve().parents[2] / "evals" / "history.jsonl"
WINDOWS = ("hour", "day", "all", "restart")
ATTEMPT = ("ok", "timeout", "error", "invalid", "low_confidence")
LANGS = ("en", "hinglish", "hi", "ta", "te", "kn", "ALL")
_INSTEAD = {
    "clarify": "asked again with the fixed question",
    "offer_options": "offered the options again (fixed)",
    "offer_prepaid": "offered prepaid again (fixed)",
    "handoff": "sent the case to the desk",
    "soft_stop": "paused for the desk",
    "no_reply": "stayed silent",
}


def percentile(values: list[int] | list[float], p: float) -> float | int | None:
    """Nearest-rank percentile: the value at rank ceil(p/100 * n) of the sorted list."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(1, math.ceil(p / 100 * len(ordered))) - 1]


def _since(window: str, now: datetime, started: datetime) -> str | None:
    if window == "hour":
        return (now - timedelta(hours=1)).isoformat()
    if window == "day":
        return (now - timedelta(hours=24)).isoformat()
    if window == "restart":
        return started.isoformat()
    return None


def _scope(include_demo: bool) -> str:
    return "" if include_demo else " AND n.shipment_awb NOT LIKE 'DEMO%'"


_JOIN = " JOIN cases k ON k.id = {t}.case_id JOIN ndr_events n ON n.ndr_id = k.ndr_id"


def _kind(status: str) -> str:
    return status.split(":", 1)[
        0
    ]  # llm_calls keeps "error:429:RESOURCE_EXHAUSTED": the type is the first part


def live(
    conn: sqlite3.Connection, window: str, now: datetime, started: datetime, *, include_demo: bool = False
) -> dict[str, Any]:
    since = _since(window, now, started)
    cut = " AND {t}.created_at >= ?" if since else ""
    args: list[Any] = [since] if since else []
    turns = conn.execute(
        "SELECT COUNT(*) FROM audit_events a" + _JOIN.format(t="a") + " WHERE a.node = 'guard'"
        + cut.format(t="a") + _scope(include_demo),
        args,
    ).fetchone()[0]  # fmt: skip
    calls = conn.execute(
        "SELECT c.trace_id, c.status, c.latency_ms, c.cost_paise FROM llm_calls c" + _JOIN.format(t="c")
        + " WHERE 1 = 1" + cut.format(t="c") + _scope(include_demo),
        args,
    ).fetchall()  # fmt: skip
    kinds = [_kind(r[1]) for r in calls]
    attempts = [(r, k) for r, k in zip(calls, kinds, strict=True) if k in ATTEMPT]
    model_turns = len({r[0] for r, _ in attempts})
    by_type: dict[str, int] = {}
    for k in kinds:
        if k != "ok":
            by_type[k] = by_type.get(k, 0) + 1
    latencies = [int(r[2] or 0) for r, _ in attempts]
    rejected = conn.execute(
        "SELECT a.safe_details_json FROM audit_events a" + _JOIN.format(t="a")
        + " WHERE a.node = 'reply' AND a.decision = 'policy'" + cut.format(t="a") + _scope(include_demo),
        args,
    ).fetchall()  # fmt: skip
    reasons: dict[str, int] = {}
    for (raw,) in rejected:
        why = json.loads(raw or "{}").get("rejected")
        if why:
            reasons[why] = reasons.get(why, 0) + 1
    n_calls, failed = len(calls), sum(by_type.values())
    paise = sum(float(r[3] or 0) for r in calls)
    return {
        "window": window,
        "since": since,
        "process_started_at": started.isoformat(),
        "turns": turns,
        "model_calls": n_calls,
        "model_attempts": len(attempts),
        "handled_by_rules": turns - model_turns,
        "handled_by_rules_pct": round(100 * (turns - model_turns) / turns, 1) if turns else None,
        "failures": {
            k: {"count": v, "rate_pct": round(100 * v / n_calls, 1)} for k, v in sorted(by_type.items())
        },
        "failure_rate_pct": round(100 * failed / n_calls, 1) if n_calls else None,
        "latency_ms": {
            "median": float(median(latencies)) if latencies else None,
            "p95": percentile(latencies, 95),
            "n": len(latencies),
        },
        "cost_inr": round(paise / 100, 2),
        "rejected_replies": {"total": sum(reasons.values()), "by_reason": reasons},
    }


def recent_failures(
    conn: sqlite3.Connection, now: datetime, started: datetime, *, window: str = "all",
    include_demo: bool = False, limit: int = 50,
) -> list[dict[str, str]]:  # fmt: skip
    """Model calls that gave no answer and replies we threw away: which case, what, and what the bot did."""
    since = _since(window, now, started)
    cut = " AND {t}.created_at >= ?" if since else ""
    args: list[Any] = [since] if since else []
    rows: list[dict[str, str]] = []
    decided = {
        (r[0], r[1]): r[2]
        for r in conn.execute("SELECT case_id, trace_id, decision FROM audit_events WHERE node = 'decide'")
    }
    for case_id, awb, trace, status, at in conn.execute(
        "SELECT c.case_id, n.shipment_awb, c.trace_id, c.status, c.created_at FROM llm_calls c"
        + _JOIN.format(t="c") + " WHERE c.status <> 'ok' AND c.status NOT LIKE 'ok:%'" + cut.format(t="c")
        + _scope(include_demo) + " ORDER BY c.created_at DESC LIMIT ?",
        [*args, limit],
    ):  # fmt: skip
        action = decided.get((case_id, trace))
        instead = _INSTEAD.get(
            action or "", "carried on with the rules" if action is None else f"carried on: {action}"
        )
        rows.append({"case_id": case_id, "awb": awb, "at": at, "type": _kind(status), "instead": instead})
    for case_id, awb, raw, at in conn.execute(
        "SELECT a.case_id, n.shipment_awb, a.safe_details_json, a.created_at FROM audit_events a"
        + _JOIN.format(t="a") + " WHERE a.node = 'reply' AND a.decision = 'policy'" + cut.format(t="a")
        + _scope(include_demo) + " ORDER BY a.created_at DESC LIMIT ?",
        [*args, limit],
    ):  # fmt: skip
        why = json.loads(raw or "{}").get("rejected")
        if why:
            rows.append({
                "case_id": case_id, "awb": awb, "at": at, "type": f"reply rejected: {why}",
                "instead": "sent the fixed reply instead of the model's text",
            })  # fmt: skip
    return sorted(rows, key=lambda r: r["at"], reverse=True)[:limit]


# ------------------------------------------------------------------ test scores (the committed history file)

_ROW_KEYS = ("date", "commit", "dirty", "model", "prompt_version", "dataset", "n", "rules_only", "with_model")


def _scores(raw: Any) -> dict[str, float] | None:
    if not isinstance(raw, dict):
        return None
    out = {k: float(v) for k, v in raw.items() if k in LANGS and isinstance(v, int | float)}
    return out or None


def scores(path: Path = HISTORY) -> dict[str, Any]:
    """One entry per run, newest first, totals only. A missing or empty file is "not run" (none invented)."""
    runs: list[dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or not all(k in row for k in ("date", "commit", "dataset")):
            continue
        clean = {k: row.get(k) for k in _ROW_KEYS}
        clean["rules_only"] = _scores(row.get("rules_only"))
        clean["with_model"] = _scores(row.get("with_model"))
        runs.append(clean)
    runs.sort(key=lambda r: str(r["date"]), reverse=True)
    return {"runs": runs, "status": "ok" if runs else "not run"}
