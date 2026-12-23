"""The demo button: sample cases on an in-memory sample TMS, clearly labelled, kept out of the real KPIs."""

from __future__ import annotations

from tests.integration.helpers import Env

TOKEN = "desk-secret"
AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Desk-User": "asha"}


def env() -> Env:
    return Env(lang="en", console_token=TOKEN)


def demo(e: Env):  # type: ignore[no-untyped-def]
    return e.http.post("/api/console/demo", headers=AUTH)


def test_the_demo_button_creates_five_labelled_cases_with_private_links() -> None:
    e = env()
    r = demo(e)
    assert r.status_code == 200
    cases = r.json()["cases"]
    assert len(cases) == 5 and len({c["awb"] for c in cases}) == 5
    assert all(c["awb"].startswith("DEMO") and c["chat_link"].startswith("/c/") for c in cases)
    rows = e.http.get("/api/console/cases", headers=AUTH).json()
    assert len(rows) == 5 and all(r["demo"] is True and "(DEMO)" in r["brand"] for r in rows)
    reasons = {r["reason_code"] for r in rows}
    assert reasons == {
        "CUSTOMER_NOT_REACHABLE", "COD_NOT_READY", "CUSTOMER_REFUSED", "ADDRESS_ISSUE",
        "FUTURE_DELIVERY_REQUESTED",
    }  # fmt: skip
    token = cases[0]["chat_link"].rsplit("/", 1)[1]
    opening = e.http.get(f"/api/chat/{token}/messages").json()["messages"][0]
    assert "(DEMO)" in opening["text"]  # the customer-facing text says it is a sample too


def test_a_demo_chat_runs_the_real_agent_against_the_sample_tms_and_never_the_real_one() -> None:
    e = env()
    case = demo(e).json()["cases"][0]
    token = case["chat_link"].rsplit("/", 1)[1]
    url = f"/api/chat/{token}/messages"
    e.http.post(url, json={"text": "kal shaam"})
    e.http.post(url, json={"text": "yes"})
    texts = " ".join(m["text"] for m in e.http.get(url).json()["messages"])
    assert "book ho gayi" in texts  # Hinglish: the sample customer prefers it
    assert e.fake.requests == []  # the configured TMS was never called
    row = e.app.state.conn.execute("SELECT outcome FROM cases WHERE id = ?", (case["case_id"],)).fetchone()
    assert row == ("reattempt",)


def test_demo_cases_do_not_count_in_the_real_kpis_unless_asked() -> None:
    e = env()
    case = demo(e).json()["cases"][0]
    token = case["chat_link"].rsplit("/", 1)[1]
    e.http.post(f"/api/chat/{token}/messages", json={"text": "kal shaam"})
    e.http.post(f"/api/chat/{token}/messages", json={"text": "yes"})
    m = e.http.get("/api/console/metrics", headers=AUTH).json()
    assert m["contacted"] == 0 and m["rescued"] == 0 and m["demo_cases"] == 5
    with_demo = e.http.get("/api/console/metrics?include_demo=true", headers=AUTH).json()
    assert with_demo["contacted"] == 5 and with_demo["rescued"] == 1


def test_pressing_it_again_adds_new_cases_up_to_a_cap() -> None:
    e = env()
    first = {c["awb"] for c in demo(e).json()["cases"]}
    second = {c["awb"] for c in demo(e).json()["cases"]}
    assert first.isdisjoint(second)
    for _ in range(8):
        last = demo(e)
    assert last.status_code == 409  # a cap, so it cannot be used to fill the database


def test_the_demo_is_off_without_the_console_token() -> None:
    off = Env(lang="en")
    assert off.http.post("/api/console/demo").status_code == 404
    assert env().http.post("/api/console/demo").status_code == 401
