"""Out-of-window days are refused even with a slot; no question is sent three times; "my address is wrong"
starts the address flow for every NDR reason; a completed return is resolved in the console."""

from __future__ import annotations

import pytest

from tests.integration.helpers import AWB, Env

REASONS = [
    "CUSTOMER_NOT_REACHABLE",
    "FUTURE_DELIVERY_REQUESTED",
    "ADDRESS_ISSUE",
    "COD_NOT_READY",
    "CUSTOMER_REFUSED",
]
WRONG = {"en": "My address is wrong", "hinglish": "mera address galat hai", "hi": "मेरा पता गलत है",
         "ta": "என் முகவரி தவறு"}  # fmt: skip


@pytest.mark.parametrize(
    "text", ["30th evening", "evening of the 30th", "30 tarikh shaam", "next week morning", "sunday evening",
             "27 ko dopahar", "30 तारीख शाम", "30ஆம் தேதி மாலை"],
)  # fmt: skip
def test_a_day_outside_the_window_is_refused_even_when_a_slot_was_given(text: str) -> None:
    env = Env(lang="en")
    cid = env.start()["conversation_id"]
    out = env.say(cid, text)[0]
    assert "Shall I book" not in out and "Which time slot" not in out
    assert env.fake.posts() == []
    assert "3 days" in out or "3 din" in out or "3 दिन" in out or "3 நாட்" in out  # the window is stated


def test_the_same_question_is_never_sent_three_times() -> None:
    env = Env(lang="en")
    cid = env.start()["conversation_id"]
    first, second, third = (env.say(cid, "30th")[0] for _ in range(3))
    assert second != first and second.endswith(first)  # never the same sentence twice in a row: reworded
    assert third != second and "NDR team" in third  # the third is a person, not the same sentence again
    assert env.app.state.conn.execute("SELECT COUNT(*) FROM handoffs").fetchone()[0] == 1


@pytest.mark.parametrize("lang", ["en", "hinglish", "hi", "ta"])
@pytest.mark.parametrize("reason", REASONS)
def test_my_address_is_wrong_starts_the_address_flow_for_every_reason(reason: str, lang: str) -> None:
    env = Env(lang=lang, reason=reason)
    cid = env.start()["conversation_id"]
    out = env.say(cid, WRONG[lang])
    assert out and env.fake.posts() == []
    conv = env.app.state.service._rt.conversations[cid]
    assert conv.addr_stage == "collect", out
    assert env.app.state.conn.execute("SELECT COUNT(*) FROM handoffs").fetchone()[0] == 0


@pytest.mark.parametrize("reason", ["CUSTOMER_NOT_REACHABLE", "COD_NOT_READY"])
def test_the_flow_then_takes_the_new_address_and_writes_it_only_after_a_yes(reason: str) -> None:
    env = Env(lang="en", reason=reason)
    cid = env.start()["conversation_id"]
    env.say(cid, "My address is wrong")
    out = env.say(cid, "Flat 302, Shanti Apartments, Sector 21, Bengaluru, pincode 560038")
    assert "update your delivery address" in out[0] and env.fake.address_updates(AWB) == 0
    env.say(cid, "yes")
    assert env.fake.address_updates(AWB) == 1


# ---------------------------------------------------------------- a completed return is resolved


TOKEN = "desk-secret"
AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Desk-User": "asha"}


def test_a_return_done_by_the_agent_shows_as_resolved_in_the_console() -> None:
    env = Env(lang="en", reason="CUSTOMER_REFUSED", console_token=TOKEN)
    cid = env.start()["conversation_id"]
    env.say(cid, "I don't want it, return it")
    env.say(cid, "yes")
    rows = env.http.get("/api/console/cases", headers=AUTH).json()
    assert [(r["state"], r["outcome"]) for r in rows] == [("resolved", "rto")]
    m = env.http.get("/api/console/metrics", headers=AUTH).json()
    assert m["resolved"] == 1 and m["rto"] == 1 and m["rescued"] == 0  # resolved, but not a rescue


def test_a_return_closed_by_the_desk_shows_as_resolved_too() -> None:
    env = Env(lang="en", reason="CUSTOMER_REFUSED", console_token=TOKEN)
    cid = env.start()["conversation_id"]
    env.http.post(f"/api/console/cases/{cid}/takeover", headers=AUTH)
    r = env.http.post(f"/api/console/cases/{cid}/close", json={"outcome": "rto"}, headers=AUTH)
    assert r.status_code == 200
    rows = env.http.get("/api/console/cases", headers=AUTH).json()
    assert [(r["state"], r["outcome"]) for r in rows] == [("resolved", "rto")]


def test_a_salary_date_is_no_cash_not_a_delivery_day() -> None:
    e = Env(lang="en", reason="COD_NOT_READY")
    cid = e.start()["conversation_id"]
    out = e.say(cid, "my salary comes on wednesday")
    assert "payment link" in out[0] and e.fake.posts() == []  # offered prepaid, booked nothing


def test_hello_bhai_on_a_hinglish_order_is_answered_in_hinglish() -> None:
    from app.messages.templates import render

    e = Env(lang="hinglish")
    cid = e.start()["conversation_id"]
    out = e.say(cid, "hello bhai")
    assert out and out[-1] == render("ask_when", "hinglish", start="today"), out  # Hinglish, as the order is
    assert "automated" in out[0] and "Which day" not in " ".join(out)


def test_a_clearly_english_message_still_switches_the_language() -> None:
    e = Env(lang="hinglish")
    cid = e.start()["conversation_id"]
    out = e.say(cid, "Please deliver it tomorrow evening, I will be at home")
    assert "Shall I book" in out[0]
