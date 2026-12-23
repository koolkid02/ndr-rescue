"""A desk reply never goes to an opted-out customer, on any channel, checked inside the lock just before
sending; a confirmed booking stays a rescue if the customer sends STOP later (opted out is counted apart)."""

from __future__ import annotations

import threading
import time

from tests.integration.helpers import AWB, Env
from tests.integration.test_whatsapp import PHONE, Outbox, inbound, world

TOKEN = "desk-secret"
AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Desk-User": "asha"}


def env() -> Env:
    return Env(lang="en", console_token=TOKEN)


def post(e: Env, path: str, body: dict | None = None):  # type: ignore[no-untyped-def]
    return e.http.post("/api/console" + path, json=body or {}, headers=AUTH)


def get(e: Env, path: str):  # type: ignore[no-untyped-def]
    return e.http.get("/api/console" + path, headers=AUTH)


def thread_texts(e: Env, case: dict) -> list[str]:  # type: ignore[type-arg]
    token = case["chat_link"].rsplit("/", 1)[1]
    return [m["text"] for m in e.http.get(f"/api/chat/{token}/messages").json()["messages"]]


def test_a_desk_reply_to_an_opted_out_customer_is_refused_and_stored_nowhere() -> None:
    e = env()
    cid = e.start()["conversation_id"]
    e.say(cid, "STOP")
    post(e, f"/cases/{cid}/takeover")
    r = post(e, f"/cases/{cid}/reply", {"text": "Please reconsider, we can still help."})
    assert r.status_code == 409 and "opted out" in r.json()["detail"].lower()
    assert e.app.state.conn.execute("SELECT COUNT(*) FROM messages WHERE sender = 'desk'").fetchone() == (0,)
    case = get(e, f"/cases/{cid}").json()["case"]
    assert case["opted_out"] is True and "reconsider" not in " ".join(
        thread_texts(e, case | {"chat_link": case["chat_link"]})
    )


def test_the_console_marks_the_case_and_disables_the_reply_box() -> None:
    e = env()
    cid = e.start()["conversation_id"]
    assert get(e, f"/cases/{cid}").json()["case"]["opted_out"] is False
    e.say(cid, "STOP")
    assert get(e, "/cases").json()[0]["opted_out"] is True
    page = e.http.get("/console").text
    assert "Customer opted out" in page and "innerHTML" not in page
    assert "ta.disabled" in page  # the reply box is switched off when the customer opted out


def test_a_whatsapp_desk_reply_is_not_sent_to_an_opted_out_number() -> None:
    e, out = world(), None
    e, out = e
    inbound(e, "hi", sid="SM1")
    inbound(e, "STOP", sid="SM2")
    cid = e.app.state.conn.execute("SELECT id FROM cases").fetchone()[0]
    h = {"Authorization": "Bearer desk", "X-Desk-User": "asha"}
    e.http.post(f"/api/console/cases/{cid}/takeover", headers=h)
    before = list(out.sent)
    r = e.http.post(f"/api/console/cases/{cid}/reply", json={"text": "Hello again"}, headers=h)
    assert (
        r.status_code == 409 and out.sent == before and isinstance(out, Outbox) and PHONE not in repr(r.text)
    )


def test_the_opt_out_is_checked_inside_the_lock_just_before_sending() -> None:
    e = env()
    cid = e.start()["conversation_id"]
    svc = e.app.state.service
    sent: list[str] = []
    svc.on_desk_reply = lambda case_id, text: sent.append(text)
    result: dict[str, object] = {}

    def desk() -> None:
        try:
            result["status"] = svc.desk_reply(cid, "Hi from the desk", "asha")
        except Exception as ex:
            result["error"] = type(ex).__name__

    t = threading.Thread(target=desk)
    with svc._lock_for(cid):  # the customer's STOP is being handled: the desk reply must wait for it
        t.start()
        time.sleep(0.2)
        svc._rt.conn.execute(
            "INSERT OR IGNORE INTO opt_outs VALUES ((SELECT phone_hash FROM pii_customers LIMIT 1), ?, 't')",
            (cid,),
        )
        svc._rt.conn.commit()
    t.join(5)
    assert result == {"error": "CustomerOptedOut"} and sent == []  # decided after the lock, not before it


def test_a_confirmed_booking_stays_a_rescue_after_a_later_stop() -> None:
    e = env()
    cid = e.start()["conversation_id"]
    e.say(cid, "tomorrow evening")
    e.say(cid, "yes")
    assert get(e, "/metrics").json()["rescued"] == 1
    e.say(cid, "STOP")
    m = get(e, "/metrics").json()
    assert (m["rescued"], m["opted_out"]) == (1, 1) and m["by_outcome"] == {"reattempt": 1}
    row = e.app.state.conn.execute("SELECT state, outcome FROM cases").fetchone()
    assert row == ("resolved", "reattempt") and e.fake.opt_outs(AWB) == 1
    assert get(e, "/cases").json()[0]["opted_out"] is True


def test_a_stop_before_any_booking_is_an_opt_out_not_a_rescue() -> None:
    e = env()
    cid = e.start()["conversation_id"]
    e.say(cid, "STOP")
    m = get(e, "/metrics").json()
    assert (m["rescued"], m["opted_out"]) == (0, 1)
    assert e.app.state.conn.execute("SELECT state, outcome FROM cases").fetchone() == ("closed", "opt_out")
