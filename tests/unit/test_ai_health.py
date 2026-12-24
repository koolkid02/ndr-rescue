"""The AI health numbers, checked by hand: shares, rates, median, p95 (nearest rank), cost, windows, demo."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.console import ai_health
from app.db.migrate import apply_migrations, connect

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
STARTED = NOW - timedelta(minutes=90)


def iso(minutes_ago: float) -> str:
    return (NOW - timedelta(minutes=minutes_ago)).isoformat()


@pytest.fixture
def db() -> sqlite3.Connection:
    conn = connect()
    apply_migrations(conn)
    return conn


def case(conn: sqlite3.Connection, n: int, awb: str) -> str:
    conn.execute("INSERT OR IGNORE INTO pii_customers VALUES ('c1', 'n', 'p', 'h', NULL, 't')")
    conn.execute(f"INSERT INTO shipments VALUES ('{awb}', 'b', 'c1', 'cod', 399, '[]', 't')")
    conn.execute(f"INSERT INTO ndr_events VALUES ('N{n}', '{awb}', 'R', NULL, 1, 't', 't')")
    conn.execute(f"INSERT INTO cases (id, ndr_id, state, created_at) VALUES ('K{n}', 'N{n}', 'replied', 't')")
    conn.commit()
    return f"K{n}"


def turn(conn: sqlite3.Connection, case_id: str, trace: str, minutes_ago: float) -> None:
    conn.execute(
        "INSERT INTO audit_events (case_id, trace_id, node, decision, safe_details_json, created_at)"
        " VALUES (?, ?, 'guard', 'cleared', '{}', ?)",
        (case_id, trace, iso(minutes_ago)),
    )


def call(conn: sqlite3.Connection, case_id: str, trace: str, status: str, ms: int, paise: float, ago: float,
         version: str = "v1") -> None:  # fmt: skip
    conn.execute(
        "INSERT INTO llm_calls (id, case_id, trace_id, node, model, input_tokens, output_tokens, cost_paise,"
        " latency_ms, status, created_at, prompt_version)"
        " VALUES (?, ?, ?, 'classify', 'm', 100, 10, ?, ?, ?, ?, ?)",
        (f"{trace}-{status}", case_id, trace, paise, ms, status, iso(ago), version),
    )


def decide(conn: sqlite3.Connection, case_id: str, trace: str, kind: str, ago: float) -> None:
    conn.execute(
        "INSERT INTO audit_events (case_id, trace_id, node, decision, safe_details_json, created_at)"
        " VALUES (?, ?, 'decide', ?, '{}', ?)",
        (case_id, trace, kind, iso(ago)),
    )


def rejected(conn: sqlite3.Connection, case_id: str, trace: str, why: str, ago: float) -> None:
    conn.execute(
        "INSERT INTO audit_events (case_id, trace_id, node, decision, safe_details_json, created_at)"
        " VALUES (?, ?, 'reply', 'policy', ?, ?)",
        (case_id, trace, json.dumps({"policy": "mixed", "rejected": why, "key": "clarify"}), iso(ago)),
    )


def seed(conn: sqlite3.Connection) -> None:
    """10 turns in the last 30 minutes on a real case, 2 on a demo case, 5 more 3 hours ago."""
    real, demo = case(conn, 1, "AWB1"), case(conn, 2, "DEMO00101")
    for i in range(10):
        turn(conn, real, f"t{i}", 5 + i)
    # four of the ten turns used the model: ok 1000 ms, ok 2000 ms, timeout 8000 ms, invalid 500 ms
    call(conn, real, "t0", "ok", 1000, 1.0, 5)
    call(conn, real, "t1", "ok", 2000, 1.5, 6)
    call(conn, real, "t2", "timeout", 8000, 0.0, 7)
    call(conn, real, "t3", "invalid", 500, 0.5, 8)
    decide(conn, real, "t2", "clarify", 7)
    decide(conn, real, "t3", "handoff", 8)
    # two more turns wanted the model but it was not called: breaker open, local rate limit (latency 0)
    call(conn, real, "t4", "circuit_open", 0, 0.0, 9)
    call(conn, real, "t5", "skipped", 0, 0.0, 10)
    rejected(conn, real, "t0", "promise", 5)
    rejected(conn, real, "t1", "commitment", 6)
    for i in range(2):  # demo turns
        turn(conn, demo, f"d{i}", 4 + i)
        call(conn, demo, f"d{i}", "ok", 9000, 50.0, 4 + i)
    for i in range(5):  # older: outside the hour and the day window? 3 hours ago: inside 24 h only
        turn(conn, real, f"o{i}", 180 + i)
    call(conn, real, "o0", "ok", 3000, 2.0, 180)
    call(conn, real, "o1", "low_confidence", 4000, 1.0, 181)
    conn.commit()


def test_an_hour_window_counts_exactly_what_is_in_it(db: sqlite3.Connection) -> None:
    seed(db)
    h = ai_health.live(db, "hour", NOW, STARTED)
    assert h["turns"] == 10 and h["model_calls"] == 6
    assert h["model_attempts"] == 4  # ok, ok, timeout, invalid; circuit_open and skipped were not calls
    assert h["handled_by_rules"] == 6 and h["handled_by_rules_pct"] == 60.0  # 10 turns, 4 reached the model
    assert h["failures"]["timeout"] == {"count": 1, "rate_pct": round(100 / 6, 1)}
    assert h["failures"]["invalid"]["count"] == 1 and h["failures"]["circuit_open"]["count"] == 1
    assert h["failures"]["skipped"]["count"] == 1 and "ok" not in h["failures"]
    assert h["failure_rate_pct"] == round(100 * 4 / 6, 1)  # 4 of the 6 model calls did not give an answer
    assert h["cost_inr"] == 0.03  # 1.0 + 1.5 + 0 + 0.5 + 0 + 0 paise = 3 paise


def test_median_and_p95_use_the_attempted_calls_only(db: sqlite3.Connection) -> None:
    seed(db)
    lat = ai_health.live(db, "hour", NOW, STARTED)["latency_ms"]
    # sorted 500, 1000, 2000, 8000: median is (1000 + 2000) / 2; nearest-rank p95 is rank ceil(0.95 * 4) = 4
    assert lat == {"median": 1500.0, "p95": 8000, "n": 4}
    assert ai_health.percentile([5], 95) == 5 and ai_health.percentile([], 95) is None
    assert (
        ai_health.percentile(list(range(1, 101)), 95) == 95
        and ai_health.percentile(list(range(1, 21)), 50) == 10
    )


def test_the_day_and_all_windows_add_the_older_turns(db: sqlite3.Connection) -> None:
    seed(db)
    day = ai_health.live(db, "day", NOW, STARTED)
    assert day["turns"] == 15 and day["model_calls"] == 8 and day["model_attempts"] == 6
    assert day["handled_by_rules"] == 9 and day["handled_by_rules_pct"] == 60.0
    assert (
        day["latency_ms"]["n"] == 6 and day["latency_ms"]["median"] == 2500.0
    )  # 500 1000 2000 3000 4000 8000: (2000 + 3000) / 2
    assert day["failures"]["low_confidence"]["count"] == 1
    assert ai_health.live(db, "all", NOW, STARTED)["turns"] == 15


def test_since_restart_starts_at_the_process_start(db: sqlite3.Connection) -> None:
    seed(db)
    r = ai_health.live(db, "restart", NOW, STARTED)  # started 90 minutes ago: the 3-hour-old turns are out
    assert (
        r["turns"] == 10
        and r["since"] == STARTED.isoformat()
        and r["process_started_at"] == STARTED.isoformat()
    )
    later = ai_health.live(db, "restart", NOW, NOW - timedelta(minutes=8))
    assert later["turns"] == 4  # only the real turns 5, 6, 7 and 8 minutes ago


def test_demo_cases_are_left_out_unless_asked(db: sqlite3.Connection) -> None:
    seed(db)
    assert ai_health.live(db, "hour", NOW, STARTED)["turns"] == 10
    with_demo = ai_health.live(db, "hour", NOW, STARTED, include_demo=True)
    assert with_demo["turns"] == 12 and with_demo["model_calls"] == 8 and with_demo["cost_inr"] == 1.03


def test_rejected_replies_are_counted_by_reason(db: sqlite3.Connection) -> None:
    seed(db)
    assert ai_health.live(db, "hour", NOW, STARTED)["rejected_replies"] == {
        "total": 2, "by_reason": {"commitment": 1, "promise": 1},
    }  # fmt: skip


def test_an_empty_database_gives_no_numbers_not_zeros_that_look_like_results(db: sqlite3.Connection) -> None:
    h = ai_health.live(db, "all", NOW, STARTED)
    assert h["turns"] == 0 and h["handled_by_rules_pct"] is None and h["failure_rate_pct"] is None
    assert h["latency_ms"] == {"median": None, "p95": None, "n": 0} and h["cost_inr"] == 0.0


def test_recent_failures_have_awb_type_and_what_the_bot_did_and_no_text(db: sqlite3.Connection) -> None:
    seed(db)
    rows = ai_health.recent_failures(db, NOW, STARTED, window="all")
    kinds = [(r["awb"], r["type"], r["instead"]) for r in rows]
    assert ("AWB1", "timeout", "asked again with the fixed question") in kinds
    assert ("AWB1", "invalid", "sent the case to the desk") in kinds
    assert ("AWB1", "reply rejected: promise", "sent the fixed reply instead of the model's text") in kinds
    assert all("DEMO" not in r["awb"] for r in rows) and all(r["case_id"] == "K1" for r in rows)
    assert set(rows[0]) == {"case_id", "awb", "at", "type", "instead"}  # nothing else, never a message
    assert [r["at"] for r in rows] == sorted((r["at"] for r in rows), reverse=True)


def test_the_prompt_version_is_saved_on_every_model_call(db: sqlite3.Connection) -> None:
    from app.db import conversations as dbc
    from app.llm.intent import IntentResult

    k = case(db, 9, "AWB9")
    dbc.add_llm_call(
        db,
        k,
        "tr",
        "classify",
        IntentResult("other", 0.9, "ok", 10, 1, 1, 0.1, "m", prompt_version="abc123"),
        NOW,
    )
    assert db.execute("SELECT prompt_version FROM llm_calls").fetchone() == ("abc123",)


# ------------------------------------------------------------------ test scores from the history file


def write(path: Path, *rows: object) -> Path:
    path.write_text("".join((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in rows))
    return path


ROW = {
    "date": "2026-12-24T10:00:00+00:00", "commit": "abc1234", "dirty": False, "model": "gemini-x",
    "prompt_version": "ab12cd34", "dataset": "samples", "n": 279,
    "rules_only": {"en": 93.3, "hi": 93.2, "hinglish": 95.2, "ta": 91.5, "ALL": 93.5},
    "with_model": {"en": 97.8, "hi": 100.0, "hinglish": 97.6, "ta": 97.9, "ALL": 98.2},
}  # fmt: skip


def test_scores_come_only_from_the_history_file_and_say_not_run_when_there_is_none(tmp_path: Path) -> None:
    assert ai_health.scores(tmp_path / "missing.jsonl") == {"runs": [], "status": "not run"}
    assert ai_health.scores(write(tmp_path / "empty.jsonl")) == {"runs": [], "status": "not run"}
    out = ai_health.scores(write(tmp_path / "h.jsonl", ROW))
    assert (
        out["status"] == "ok"
        and out["runs"][0]["with_model"]["ALL"] == 98.2
        and out["runs"][0]["commit"] == "abc1234"
    )


def test_a_run_without_the_model_shows_the_model_column_as_not_run(tmp_path: Path) -> None:
    out = ai_health.scores(write(tmp_path / "h.jsonl", {**ROW, "with_model": None, "model": "none"}))
    assert out["runs"][0]["with_model"] is None  # the page prints "not run": no number is made up


def test_scores_are_totals_only_unknown_keys_are_dropped_and_bad_lines_skipped(tmp_path: Path) -> None:
    dirty = {**ROW, "text": "a customer sentence", "rules_only": {**ROW["rules_only"], "note": "free text"}}  # type: ignore[dict-item]
    path = write(
        tmp_path / "h.jsonl",
        "not json",
        {"date": "x"},
        dirty,
        {**ROW, "commit": "later", "date": "2026-12-25T00:00:00+00:00"},
    )
    runs = ai_health.scores(path)["runs"]
    assert [r["commit"] for r in runs] == ["later", "abc1234"]  # newest first; the two bad lines are skipped
    assert "text" not in runs[1] and "note" not in runs[1]["rules_only"]
    assert set(runs[1]) == {
        "date", "commit", "dirty", "model", "prompt_version", "dataset", "n", "rules_only", "with_model",
    }  # fmt: skip
