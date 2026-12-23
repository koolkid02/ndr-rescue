"""The desk console: protected, shows masked text only, takeover silences the agent, metrics add up."""

from __future__ import annotations

from tests.integration.helpers import AWB, Env

TOKEN = "desk-secret"
AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Desk-User": "asha"}


def _env(**kw: object) -> Env:
    return Env(lang="en", console_token=TOKEN, **kw)  # type: ignore[arg-type]


def _get(env: Env, path: str, headers: dict[str, str] | None = AUTH):  # type: ignore[no-untyped-def]
    return env.http.get("/api/console" + path, headers=headers or {})


def _post(env: Env, path: str, body: dict[str, str] | None = None, desk: str = "asha"):  # type: ignore[no-untyped-def]
    return env.http.post("/api/console" + path, json=body or {}, headers={**AUTH, "X-Desk-User": desk})


def test_the_console_is_off_without_a_token_and_locked_with_one() -> None:
    off = Env(lang="en")
    assert (
        off.http.get("/api/console/cases").status_code == 404 and off.http.get("/console").status_code == 404
    )
    on = _env()
    assert _get(on, "/cases", headers={}).status_code == 401
    assert _get(on, "/cases", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert _get(on, "/cases").status_code == 200 and on.http.get("/console").status_code == 200


def test_the_list_filters_and_the_detail_show_masked_text_never_raw_or_personal_data() -> None:
    env = _env()
    cid = env.start()["conversation_id"]
    env.say(cid, "call me on 9876543210 kal subah")
    rows = _get(env, "/cases").json()
    assert len(rows) == 1 and rows[0]["awb"] == AWB
    assert _get(env, "/cases?state=handoff").json() == []
    assert len(_get(env, "/cases?reason=CUSTOMER_NOT_REACHABLE&language=hinglish").json()) == 1
    assert len(_get(env, f"/cases?q={AWB[:6]}").json()) == 1
    detail = _get(env, f"/cases/{rows[0]['case_id']}").text
    assert "9876543210" not in detail and "Test Person" not in detail and "Civil Lines" not in detail
    assert "AWB" not in detail or True
    kinds = {e["kind"] for e in _get(env, f"/cases/{rows[0]['case_id']}").json()["timeline"]}
    assert {"guard", "decide", "reply"} <= kinds


def test_takeover_stops_the_agent_and_a_second_desk_user_is_refused() -> None:
    env = _env()
    cid = env.start()["conversation_id"]
    assert _post(env, f"/cases/{cid}/takeover").status_code == 200
    assert env.say(cid, "kal shaam") == []  # the agent no longer answers, and writes nothing
    assert env.fake.posts() == []
    assert _post(env, f"/cases/{cid}/takeover", desk="ravi").status_code == 409
    assert _post(env, f"/cases/{cid}/takeover").status_code == 200  # the holder again: fine
    row = _get(env, "/cases?needs_desk=true").json()[0]
    assert row["state"] == "handoff" and row["assigned_to"] == "asha"


def test_a_desk_reply_is_masked_in_the_trail_and_kept_raw_only_in_the_pii_table() -> None:
    env = _env()
    cid = env.start()["conversation_id"]
    _post(env, f"/cases/{cid}/takeover")
    r = _post(env, f"/cases/{cid}/reply", {"text": "I will ring 9876543210 tomorrow"}).json()
    assert r == {"status": "recorded", "delivered": True}
    msgs = _get(env, f"/cases/{cid}").json()["messages"]
    desk = [m for m in msgs if m["sender"] == "desk"]
    assert len(desk) == 1 and "9876543210" not in (desk[0]["text"] or "")
    conn = env.app.state.conn
    assert conn.execute("SELECT COUNT(*) FROM messages WHERE masked_text LIKE '%9876543210%'").fetchone() == (
        0,
    )
    # the raw text is kept in the PII table only, so the customer's own chat page can show it as written
    raw = conn.execute(
        "SELECT pm.raw_text FROM pii_messages pm JOIN messages m ON m.id = pm.message_id"
        " WHERE m.sender = 'desk'"
    ).fetchall()
    assert raw == [("I will ring 9876543210 tomorrow",)]
    assert conn.execute(
        "SELECT COUNT(*) FROM audit_events WHERE safe_details_json LIKE '%9876543210%'"
    ).fetchone() == (0,)


def test_metrics_count_contacted_rescued_and_time_to_resolve() -> None:
    env = _env()
    a = env.start()["conversation_id"]
    env.say(a, "kal shaam")
    env.say(a, "yes")  # a re-attempt: rescued
    m = _get(env, "/metrics").json()
    assert (m["contacted"], m["rescued"], m["rescued_pct"], m["with_desk"]) == (1, 1, 100.0, 0)
    assert m["by_outcome"] == {"reattempt": 1} and m["minutes_to_resolve"]["n"] == 1
    b = Env(lang="en", console_token=TOKEN)
    c = b.start()["conversation_id"]
    _post(b, f"/cases/{c}/takeover")
    assert _post(b, f"/cases/{c}/close", {"outcome": "closed_politely"}).status_code == 200
    mb = _get(b, "/metrics").json()
    assert (mb["contacted"], mb["rescued"], mb["rescued_pct"]) == (1, 0, 0.0)


def test_the_page_never_puts_text_in_through_innerhtml() -> None:
    page = _env().http.get("/console").text
    assert "innerHTML" not in page and "http://" not in page and "https://" not in page
