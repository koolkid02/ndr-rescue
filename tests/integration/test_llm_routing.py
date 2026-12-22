"""The classifier inside the real conversation: where it is used, where it never is, and refusal and RTO."""

from __future__ import annotations

from tests.fakes import FakeClassifier
from tests.integration.helpers import AWB, Env

ANSWERS = {
    "never": "never_ordered",
    "dont want": "refusal",
    "idiot": "abuse",
    "cricket": "off_topic",
    "cash": "payment",
    "leave me": "opt_out",
}


def refused(clf: object = None, lang: str = "en") -> tuple[Env, str]:
    e = Env(lang=lang, reason="CUSTOMER_REFUSED", classifier=clf)
    return e, e.start()["conversation_id"]


def test_a_refused_case_asks_why_and_offers_a_slot_or_a_return() -> None:
    e = Env(lang="en", reason="CUSTOMER_REFUSED")
    assert "refused at the door" in e.start()["messages"][0]["text"]


def test_never_ordered_proposes_the_return_and_only_a_yes_writes_it() -> None:
    e, cid = refused(FakeClassifier(ANSWERS))
    out = e.say(cid, "I never placed this order")
    assert "go back to the seller" in out[0] and e.fake.rtos(AWB) == 0  # asked, nothing written
    done = e.say(cid, "Yes")
    assert "go back to the seller" in done[0] and e.fake.rtos(AWB) == 1
    assert e.fake.shipments[AWB]["status"] == "RTO_CONFIRMED"
    assert "NDR team" in e.say(cid, "wait, deliver tomorrow")[0]  # nothing automatic after a return
    assert e.fake.posts() == [] and e.fake.rtos(AWB) == 1


def test_a_customer_who_prefers_a_new_day_over_the_return_gets_the_booking() -> None:
    e, cid = refused(FakeClassifier(ANSWERS))
    e.say(cid, "I dont want it")
    assert "Shall I book" in e.say(cid, "Deliver tomorrow evening instead")[0]
    e.say(cid, "Yes")
    assert e.fake.next_attempt(AWB) == ("2026-12-22", "evening") and e.fake.rtos(AWB) == 0


def test_declining_the_return_offers_the_options_again() -> None:
    e, cid = refused(FakeClassifier(ANSWERS))
    e.say(cid, "I dont want it")
    assert "another day, or arrange a return" in e.say(cid, "No")[0] and e.fake.rtos(AWB) == 0


def test_a_lost_rto_response_is_written_once() -> None:
    e, cid = refused(FakeClassifier(ANSWERS))
    e.say(cid, "I never ordered it")
    e.fake.inject("rto", *["drop"] * 5)
    assert "go back to the seller" in e.say(cid, "Yes")[0] and e.fake.rtos(AWB) == 1


def test_a_return_after_a_booking_goes_to_the_desk_not_the_tms() -> None:
    e = Env(lang="en", classifier=FakeClassifier(ANSWERS))
    cid = e.start()["conversation_id"]
    e.say(cid, "Tomorrow evening"), e.say(cid, "Yes")
    assert "NDR team" in e.say(cid, "I never ordered this")[0] and e.fake.rtos(AWB) == 0


def test_the_model_never_overrides_stop_and_cannot_stop_anyone_on_its_own() -> None:
    clf = FakeClassifier(ANSWERS)
    e = Env(lang="en", classifier=clf)
    cid = e.start()["conversation_id"]
    assert e.say(cid, "STOP") and clf.seen == []  # a rules STOP never reaches the model
    e2 = Env(lang="en", classifier=FakeClassifier(ANSWERS))
    c2 = e2.start()["conversation_id"]
    assert e2.say(c2, "leave me out of this") == []  # the model suspects a stop: no more automatic messages
    assert e2.fake.opt_outs(AWB) == 0 and [
        r[0] for r in e2.app.state.conn.execute("SELECT reason FROM handoffs")
    ] == ["llm_suspects_opt_out"]


def test_abuse_ends_politely_and_off_topic_is_steered_back() -> None:
    e = Env(lang="en", classifier=FakeClassifier(ANSWERS))
    cid = e.start()["conversation_id"]
    assert "did not understand" in e.say(cid, "what about the cricket")[0]
    assert "NDR team" in e.say(cid, "you idiot")[0] and e.fake.posts() == []


def test_the_model_is_not_called_when_the_rules_already_know() -> None:
    clf = FakeClassifier(ANSWERS)
    e = Env(lang="en", classifier=clf)
    cid = e.start()["conversation_id"]
    e.say(cid, "Tomorrow evening please")  # a day and slot: the rules decide
    e.say(cid, "Yes")  # a confirmation: the rules decide
    assert clf.seen == []


def test_nothing_goes_to_the_model_in_an_address_case_or_when_an_address_is_present() -> None:
    clf = FakeClassifier(ANSWERS)
    e = Env(lang="en", reason="ADDRESS_ISSUE", classifier=clf)
    cid = e.start()["conversation_id"]
    e.say(cid, "I never ordered this"), e.say(cid, "what about the cricket")
    assert clf.seen == []  # an ADDRESS_ISSUE case: the model sees nothing at all
    clf2 = FakeClassifier(ANSWERS)
    e2 = Env(lang="en", classifier=clf2)
    c2 = e2.start()["conversation_id"]
    e2.say(c2, "cricket score near SBI ATM")  # a landmark is an address
    assert clf2.seen == []


def test_what_the_model_is_shown_holds_no_personal_data_and_every_call_is_logged() -> None:
    clf = FakeClassifier(ANSWERS)
    e = Env(lang="en", classifier=clf)
    cid = e.start()["conversation_id"]
    e.say(cid, "my name is Suresh Kumar, call 9876543210, I will pay cash later")
    shown = " ".join(str(r.text) for r in clf.seen)
    assert shown and all(x not in shown for x in ("Suresh", "Kumar", "9876543210"))
    assert "{phone}" in shown and "{name}" in shown
    row = e.app.state.conn.execute(
        "SELECT model, input_tokens, output_tokens, cost_paise, status FROM llm_calls"
    ).fetchone()
    assert row == ("fake", 80, 5, 0.0, "ok")  # tokens, cost and status: never the text


def test_when_the_model_fails_the_conversation_carries_on_with_the_rules() -> None:
    e = Env(lang="en", classifier=FakeClassifier(ANSWERS, status="timeout"))
    cid = e.start()["conversation_id"]
    assert (
        "did not understand" in e.say(cid, "that thing from last week, you know")[0]
    )  # fell back: the rules' own answer
    assert "Shall I book" in e.say(cid, "tomorrow evening")[0]


def test_when_the_model_fails_it_asks_a_clarifying_question_and_never_acts() -> None:
    from tests.fakes import FakeClassifier as Clf

    for status in ("timeout", "error", "invalid", "circuit_open", "skipped"):
        e = Env(lang="en", classifier=Clf({"thing": "refusal"}, status=status))
        cid = e.start()["conversation_id"]
        out = e.say(cid, "that thing from last week, you know")
        assert "did not understand" in out[0], status  # a clarifying question
        assert e.fake.posts() == [] and e.fake.rtos(AWB) == 0 and e.fake.opt_outs(AWB) == 0, status
