"""The two eval hooks, end to end through FastAPI against the fake TMS.

Everything the customer sees is a fixed sentence; every TMS write happens before the reply that
reports it. These tests drive real conversations: the hooks, the graph, the guard, the writer.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.conftest import KEY, MON, ist_morning
from tests.fake_tms import FakeClock, FakeTms

AWB, NDR = "DLVHOOK0001", "NDRHOOK0001"


class Env:
    def __init__(
        self, *, lang: str | None = "hinglish", reason: str = "CUSTOMER_NOT_REACHABLE", enabled: bool = True
    ):
        self.clock = FakeClock()
        self.fake = FakeTms(today=MON, clock=self.clock, api_key=KEY)
        self.fake.add_shipment(AWB)
        self.fake.add_ndr(AWB, NDR, reason_code=reason)
        self.fake.ndrs[0]["customer"]["preferred_language"] = lang
        self.today = [MON]
        settings = Settings(eval_hooks_enabled=enabled, phone_hash_key="test-hash-key")
        self.app = create_app(
            settings,
            transport_factory=lambda: self.fake,
            clock=lambda: ist_morning(self.today[0]),
            sleep=self.clock.sleep,
        )
        self.http = TestClient(self.app)

    def start(self, awb: str = AWB, key: str = KEY) -> dict[str, Any]:
        r = self.http.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": key})
        assert r.status_code == 200, r.text
        return r.json()  # type: ignore[no-any-return]

    def say(self, cid: str, text: str) -> list[str]:
        r = self.http.post(f"/api/eval/conversations/{cid}/messages", json={"text": text})
        assert r.status_code == 200, r.text
        return [m["text"] for m in r.json()["messages"]]


@pytest.fixture
def env() -> Env:
    return Env()


# ------------------------------------------------------------------ the first message


def test_hook_one_reads_the_ndr_and_opens_with_brand_item_and_amount(env: Env) -> None:
    out = env.start()
    assert out["conversation_id"]
    text = out["messages"][0]["text"]
    assert "Wakefit" in text and "Kurta" in text and "₹399" in text  # brand, item, amount due
    assert "Namaste" in text  # the customer's language: Hinglish


def test_an_unknown_language_opens_bilingually(env: Env) -> None:
    e = Env(lang=None)
    text = e.start()["messages"][0]["text"]
    assert "Hi!" in text and "Namaste" in text  # English then Hinglish, then we mirror


def test_the_opening_follows_the_reason_code() -> None:
    e = Env(lang="en", reason="FUTURE_DELIVERY_REQUESTED")
    assert "later delivery" in e.start()["messages"][0]["text"]


def test_starting_twice_gives_the_same_conversation(env: Env) -> None:
    a, b = env.start(), env.start()
    assert a["conversation_id"] == b["conversation_id"]


def test_unknown_awb_and_bad_key_have_clear_errors(env: Env) -> None:
    r = env.http.post("/api/eval/conversations", json={"awb": "NOPE", "tms_api_key": KEY})
    assert r.status_code == 404 and r.json()["error"]["code"] == "NDR_NOT_FOUND"
    r = env.http.post("/api/eval/conversations", json={"awb": AWB, "tms_api_key": "wrong"})
    assert r.status_code == 401
    r = env.http.post("/api/eval/conversations/nope/messages", json={"text": "hi"})
    assert r.status_code == 404


def test_the_hooks_are_off_unless_the_flag_is_on() -> None:
    e = Env(enabled=False)
    assert e.http.post("/api/eval/conversations", json={"awb": AWB, "tms_api_key": KEY}).status_code == 404
    assert e.http.post("/api/eval/conversations/x/messages", json={"text": "hi"}).status_code == 404
    assert e.http.get("/health").json() == {"status": "ok"}


# ------------------------------------------------------------------ one reschedule, end to end


def test_a_reschedule_is_confirmed_before_it_is_written_and_verified_after(env: Env) -> None:
    cid = env.start()["conversation_id"]
    proposal = env.say(cid, "kal shaam ko bhej do")
    assert "Tue 22 Dec" in proposal[0] and "shaam" in proposal[0] and "YES" in proposal[0]
    assert env.fake.posts() == [] and env.fake.applied(AWB) == 0  # nothing written before the "haan"

    done = env.say(cid, "haan")
    assert "Tue 22 Dec" in done[0] and "book ho gayi" in done[0]
    assert env.fake.next_attempt(AWB) == ("2026-12-22", "evening") and env.fake.applied(AWB) == 1


def test_day_and_slot_can_arrive_in_separate_messages(env: Env) -> None:
    cid = env.start()["conversation_id"]
    assert "slot" in env.say(cid, "parso")[0].lower()  # asks for the slot
    assert "YES" in env.say(cid, "subah")[0]
    env.say(cid, "haan")
    assert env.fake.next_attempt(AWB) == ("2026-12-23", "morning")


def test_english_tamil_and_hindi_all_reach_the_same_booking() -> None:
    cases = [("en", "Deliver tomorrow in the evening please", "Yes, correct"),
             ("ta", "நாளை மாலை வாருங்கள்", "ஆம், சரி"),
             ("hi", "कल शाम को भेज दीजिए", "हाँ सही है")]  # fmt: skip
    for lang, ask, yes in cases:
        e = Env(lang=lang)
        cid = e.start()["conversation_id"]
        e.say(cid, ask)
        e.say(cid, yes)
        assert e.fake.next_attempt(AWB) == ("2026-12-22", "evening"), lang


def test_the_reply_mirrors_the_customers_language(env: Env) -> None:
    cid = env.start()["conversation_id"]  # opened in Hinglish
    reply = env.say(cid, "Deliver tomorrow in the evening please")
    assert "Shall I book" in reply[0]  # the customer wrote English: reply in English


def test_a_declined_proposal_writes_nothing_and_asks_again(env: Env) -> None:
    cid = env.start()["conversation_id"]
    env.say(cid, "kal shaam")
    assert "Kaunsa din" in env.say(cid, "nahi")[0]
    assert env.fake.posts() == []


def test_changing_the_details_while_confirming_reconfirms_the_new_ones(env: Env) -> None:
    cid = env.start()["conversation_id"]
    env.say(cid, "kal shaam")
    again = env.say(cid, "haan par parso subah")  # a "yes" that also changes the plan
    assert "Wed 23 Dec" in again[0] and "YES" in again[0] and env.fake.posts() == []
    env.say(cid, "haan")
    assert env.fake.next_attempt(AWB) == ("2026-12-23", "morning")


def test_a_bad_day_is_refused_in_the_customers_words_not_booked(env: Env) -> None:
    cid = env.start()["conversation_id"]
    reply = env.say(cid, "next week shaam")
    assert "3 din" in reply[0] and env.fake.posts() == []


def test_a_repeated_yes_does_not_book_twice(env: Env) -> None:
    cid = env.start()["conversation_id"]
    env.say(cid, "kal shaam")
    env.say(cid, "haan")
    env.say(cid, "haan")
    assert len(env.fake.posts()) == 1 and env.fake.applied(AWB) == 1


# ------------------------------------------------------------------ failures in the TMS


def test_a_lost_write_response_still_books_once_and_tells_the_truth(env: Env) -> None:
    cid = env.start()["conversation_id"]
    env.say(cid, "kal shaam")
    env.fake.inject("reattempt", *["drop"] * 5)  # the write lands; every answer is lost
    reply = env.say(cid, "haan")
    assert "book ho gayi" in reply[0] and env.fake.applied(AWB) == 1


def test_when_the_tms_stays_down_we_never_claim_it_is_done(env: Env) -> None:
    cid = env.start()["conversation_id"]
    env.say(cid, "kal shaam")
    env.fake.inject("reattempt", *["timeout"] * 5)
    env.fake.inject("shipment", *["timeout"] * 5)
    reply = env.say(cid, "haan")
    assert "check" in reply[0] and "book ho gayi" not in reply[0]
    # the TMS recovers; the next message settles it and only then says it is booked
    again = env.say(cid, "ok")
    assert "book ho gayi" in again[0] and env.fake.applied(AWB) == 1
    assert len({r.idem_key for r in env.fake.posts()}) == 1  # many tries, one key, one booking


def test_a_429_is_waited_out_before_the_reply(env: Env) -> None:
    cid = env.start()["conversation_id"]
    env.say(cid, "kal shaam")
    env.fake.inject("reattempt", "429:3")
    assert "book ho gayi" in env.say(cid, "haan")[0]
    assert 3.0 in env.clock.sleeps


# ------------------------------------------------------------------ one automatic change, then the desk


def test_tue_to_wed_to_tue_through_the_hooks(env: Env) -> None:
    cid = env.start()["conversation_id"]
    env.say(cid, "kal shaam"), env.say(cid, "haan")
    assert env.fake.next_attempt(AWB) == ("2026-12-22", "evening")

    env.say(cid, "parso shaam kar do")  # a change
    assert "book ho gayi" in env.say(cid, "haan")[0]
    assert env.fake.next_attempt(AWB) == ("2026-12-23", "evening")

    third = env.say(cid, "kal shaam wapas kar do")  # a second change: the desk's
    assert "nahi badal sakta" in third[0]  # we do not claim it changed
    assert env.fake.next_attempt(AWB) == ("2026-12-23", "evening") and env.fake.applied(AWB) == 2
    assert env.say(cid, "hello") == []  # with the desk now: no more automatic replies


def test_a_change_on_the_day_goes_to_the_desk(env: Env) -> None:
    cid = env.start()["conversation_id"]
    env.say(cid, "kal shaam"), env.say(cid, "haan")
    env.today[0] = date(2026, 12, 22)  # it is now the day of the delivery
    env.fake.today = date(2026, 12, 22)
    assert "nahi badal sakta" in env.say(cid, "parso subah")[0]
    assert env.fake.applied(AWB) == 1


# ------------------------------------------------------------------ STOP


def test_stop_opts_out_in_the_tms_and_the_agent_goes_silent(env: Env) -> None:
    cid = env.start()["conversation_id"]
    assert env.say(cid, "STOP") == []  # never message again, not even an acknowledgement
    assert env.fake.opt_outs(AWB) == 1 and env.fake.shipments[AWB]["opted_out"] is True
    assert env.say(cid, "kal shaam ko aana") == [] and env.fake.posts() == []


def test_stop_bhejna_band_karo_opts_out_but_stop_wasting_my_time_does_not(env: Env) -> None:
    cid = env.start()["conversation_id"]
    assert env.say(cid, "stop wasting my time")  # anger: the agent still answers
    assert env.fake.opt_outs(AWB) == 0
    assert env.say(cid, "stop bhejna band karo") == []
    assert env.fake.opt_outs(AWB) == 1


def test_stop_while_a_confirmation_is_pending_wins(env: Env) -> None:
    cid = env.start()["conversation_id"]
    env.say(cid, "kal shaam")
    assert env.say(cid, "haan, stop messaging me") == []
    assert env.fake.posts() == [] and env.fake.opt_outs(AWB) == 1


def test_a_customer_opted_out_in_the_tms_is_never_messaged(env: Env) -> None:
    env.fake.shipments[AWB]["opted_out"] = True
    out = env.start()
    assert out["messages"] == []


def test_a_customer_who_opted_out_stays_blocked_on_a_second_start(env: Env) -> None:
    cid = env.start()["conversation_id"]
    env.say(cid, "STOP")
    assert env.start()["messages"] == []


# ------------------------------------------------------------------ not in this slice, and unclear input


def test_other_reasons_open_politely_and_hand_the_reply_to_the_desk() -> None:
    e = Env(lang="en", reason="ADDRESS_ISSUE")
    cid = e.start()["conversation_id"]
    assert "Our NDR team" in e.say(cid, "the address is Flat 12, Gandhi Nagar")[0]
    assert e.fake.posts() == []


def test_unclear_messages_are_asked_again_then_handed_over(env: Env) -> None:
    cid = env.start()["conversation_id"]
    assert "did not understand" in env.say(cid, "blah blah")[0]  # English in, English out
    assert (
        "did not understand" in env.say(cid, "hmm")[0]
    )  # one word says nothing about language: keep English
    assert "NDR team will contact" in env.say(cid, "what")[0]  # third time: a person takes over


def test_empty_messages_get_no_reply(env: Env) -> None:
    cid = env.start()["conversation_id"]
    assert env.say(cid, "   ") == []


# ------------------------------------------------------------------ privacy and secrets


def test_the_tms_key_is_never_logged_stored_or_echoed(env: Env, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    secret_key = "super-secret-tms-key"
    env.fake._key = secret_key  # noqa: SLF001
    env.start(key=secret_key)
    r = env.http.post("/api/eval/conversations", json={"tms_api_key": secret_key})  # missing awb
    assert r.status_code == 422 and secret_key not in r.text
    assert secret_key not in caplog.text


def test_no_customer_value_reaches_a_log_or_the_trail_in_the_clear(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    cid = env.start()["conversation_id"]
    env.say(cid, "mera number 9876543210 hai, mera naam Suresh Kumar, kal shaam ko aana")
    assert "9876543210" not in caplog.text and "Suresh" not in caplog.text
    conn = env.app.state.conn
    trail = " ".join(str(r) for r in conn.execute("SELECT safe_details_json FROM audit_events"))
    masked = " ".join(
        str(r[0]) for r in conn.execute("SELECT masked_text FROM messages WHERE sender='customer'")
    )
    for secret in ("9876543210", "Suresh", "Kumar", "Test Person", "9000000000"):
        assert secret not in trail and secret not in masked
    assert "{phone}" in masked and "{name}" in masked


def test_raw_text_lives_only_in_the_pii_table_with_a_retention_date(env: Env) -> None:
    cid = env.start()["conversation_id"]
    env.say(cid, "kal shaam")
    conn = env.app.state.conn
    raw = conn.execute("SELECT raw_text, delete_after FROM pii_messages").fetchall()
    assert raw and raw[0][0] == "kal shaam" and raw[0][1].startswith("2027-01-")
    masked = conn.execute("SELECT masked_text, guard_status FROM messages WHERE sender='customer'").fetchone()
    assert masked == ("kal shaam", "cleared")


def test_every_turn_leaves_an_audit_trail_per_node(env: Env) -> None:
    cid = env.start()["conversation_id"]
    env.say(cid, "kal shaam"), env.say(cid, "haan")
    nodes = [r[0] for r in env.app.state.conn.execute("SELECT node FROM audit_events ORDER BY id")]
    assert {"guard", "resolve", "decide", "act", "reply"} <= set(nodes)
    states = [r[0] for r in env.app.state.conn.execute("SELECT state FROM cases")]
    assert states == ["resolved"]
