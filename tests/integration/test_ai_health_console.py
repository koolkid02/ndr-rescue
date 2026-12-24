"""The AI health tab API: behind the console token, built from real conversations, never any message text."""

from __future__ import annotations

from app.llm.gemini import PROMPT_VERSION, GeminiClassifier
from tests.fakes import ScriptedModel
from tests.integration.helpers import AWB, Env
from tests.integration.test_model_context import Capture

TOKEN = "desk-secret"
AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Desk-User": "asha"}
SECRET = "the purple giraffe is quite lovely"  # a customer sentence that must never come back out


def get(e: Env, query: str = ""):  # type: ignore[no-untyped-def]
    return e.http.get("/api/console/ai-health" + query, headers=AUTH)


def test_it_needs_the_console_token_and_is_off_without_one() -> None:
    e = Env(lang="en", console_token=TOKEN, classifier=ScriptedModel(None))
    assert e.http.get("/api/console/ai-health").status_code == 401
    assert Env(lang="en").http.get("/api/console/ai-health").status_code == 404
    assert get(e, "?window=week").status_code == 422  # only hour, day, all or restart


def test_live_numbers_come_from_real_conversations_and_failures_name_the_case() -> None:
    e = Env(  # the real history file has real runs in it: point the test at a file that is not there
        lang="en", console_token=TOKEN, classifier=ScriptedModel(None, status="timeout"),
        settings_extra={"eval_history_path": "/nonexistent/history.jsonl"},
    )  # fmt: skip
    cid = e.start()["conversation_id"]
    e.say(cid, "tomorrow evening")  # the rules handle it
    e.say(cid, "no")
    e.say(cid, SECRET)  # unclear: the model is asked, and times out
    body = get(e, "?window=all").json()
    live = body["live"]
    assert live["turns"] == 3 and live["model_calls"] == 1 and live["model_attempts"] == 1
    assert live["handled_by_rules"] == 2 and live["handled_by_rules_pct"] == 66.7
    assert live["failures"]["timeout"]["count"] == 1 and live["failure_rate_pct"] == 100.0
    assert live["process_started_at"] and body["scores"] == {"runs": [], "status": "not run"}
    (row,) = body["failures"]
    assert (
        row["awb"] == AWB
        and row["type"] == "timeout"
        and row["instead"] == "asked again with the fixed question"
    )
    assert row["case_id"] == cid and set(row) == {"case_id", "awb", "at", "type", "instead"}
    assert "purple giraffe" not in get(e, "?window=all").text  # no message text, anywhere in the answer


def test_the_windows_and_the_demo_filter_apply() -> None:
    e = Env(lang="en", console_token=TOKEN, classifier=ScriptedModel(None, status="timeout"))
    case = e.http.post("/api/console/demo", headers=AUTH).json()["cases"][0]
    token = case["chat_link"].rsplit("/", 1)[1]
    e.http.post(f"/api/chat/{token}/messages", json={"text": "kal shaam"})
    assert get(e, "?window=all").json()["live"]["turns"] == 0  # demo cases are left out by default
    assert get(e, "?window=all&include_demo=true").json()["live"]["turns"] == 1
    assert (
        get(e, "?window=hour").json()["live"]["turns"] == 0 and get(e, "?window=restart").status_code == 200
    )


def test_every_model_call_saves_the_prompt_version() -> None:
    cap = Capture("other")
    e = Env(lang="en", console_token=TOKEN, classifier=GeminiClassifier("k", "m", post=cap))
    cid = e.start()["conversation_id"]
    e.say(cid, "the purple giraffe")
    rows = e.app.state.conn.execute("SELECT prompt_version FROM llm_calls").fetchall()
    assert rows == [(PROMPT_VERSION,)] and len(PROMPT_VERSION) == 8


def test_the_page_has_the_tab_and_still_never_uses_innerhtml() -> None:
    page = Env(lang="en", console_token=TOKEN).http.get("/console").text
    assert "AI health" in page and "since last restart" in page.lower() and "not run" in page
    assert "innerHTML" not in page and "http://" not in page and "https://" not in page
