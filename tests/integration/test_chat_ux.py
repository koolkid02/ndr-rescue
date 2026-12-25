# ruff: noqa: E501
"""The chat answers questions about the order first, then asks for a day and slot; a dispute gets an apology and
the courier's record; a denial or a question about a refusal never offers a return; spelling slips in days and
times are understood (and still confirmed); the same sentence is never sent twice in a row."""

from __future__ import annotations

from datetime import date

import pytest

from app.agent.answers import reason_text
from app.agent.resolve.resolver import resolve
from app.agent.resolve.typos import fix_typos
from app.messages.templates import render
from tests.fakes import ScriptedModel
from tests.integration.helpers import AWB, Env

TOKEN = "desk-secret"
AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Desk-User": "asha"}
LANGS = ["en", "hinglish", "hi", "ta"]
THU = date(2026, 12, 24)  # so that Saturday is inside today..+3

# ------------------------------------------------------------------ spelling slips


@pytest.mark.parametrize(
    ("text", "day_offset"),
    [
        ("tday", 0),
        ("tdy", 0),
        ("2day", 0),
        ("tmrw", 1),
        ("tmr", 1),
        ("tomorow", 1),
        ("kl", 1),
        ("tomrrow", 1),
    ],
)
def test_a_slipped_day_word_is_read_as_the_day(text: str, day_offset: int) -> None:
    f = resolve(text, THU).safe
    assert not isinstance(f.date, str) and (f.date - THU).days == day_offset, text


@pytest.mark.parametrize(
    ("text", "slot"),
    [("evng", "evening"), ("evning", "evening"), ("eve", "evening"), ("mrng", "morning"), ("afternon", "afternoon"),
     ("sham", "evening"), ("shyam", "evening"), ("evenning", "evening"), ("mornig", "morning"), ("afternoom", "afternoon")],
)  # fmt: skip
def test_a_slipped_slot_word_is_read_as_the_slot(text: str, slot: str) -> None:
    assert resolve(text, THU).safe.slot == slot, text


def test_saterday_and_tonight() -> None:
    sat = resolve("saterday", THU).safe
    assert not isinstance(sat.date, str) and sat.date.weekday() == 5
    tonight = resolve("tonight", THU).safe
    assert tonight.date == THU and tonight.slot == "evening"
    both = resolve("kl shyam", THU).safe
    assert both.date == date(2026, 12, 25) and both.slot == "evening"


@pytest.mark.parametrize(
    "text",
    ["mourning", "monkey", "money", "evenly", "satellite", "weekend", "evenings", "morbid", "tomorrow's"],
)
def test_ordinary_words_are_left_alone(text: str) -> None:
    f = resolve(text, THU).safe
    assert (f.slot == "unknown") or text in ("evenings", "tomorrow's"), text
    assert fix_typos(text) == text or text in ("evenings",)


def test_only_the_date_and_time_reading_sees_the_corrected_text() -> None:
    assert fix_typos("stop calling me tday") == "stop calling me today"  # the copy used for dates only
    assert resolve("stop", THU).safe.opt_out == "opt_out"  # STOP is read from the customer's own words


def test_a_wrong_guess_cannot_book_the_customer_confirms_first() -> None:
    e = Env(lang="en")
    cid = e.start()["conversation_id"]
    out = e.say(cid, "tmrw evning please")
    assert "Shall I book" in out[0] and "evening" in out[0] and e.fake.applied(AWB) == 0
    assert "Done" in e.say(cid, "yes")[0] and e.fake.applied(AWB) == 1


# ------------------------------------------------------------------ questions about the order

QUESTIONS = {
    "address": {"en": "which address did you deliver it to?", "hinglish": "kaun sa address par bheja tha?", "hi": "किस पते पर डिलीवर किया?", "ta": "எந்த முகவரிக்கு அனுப்பினீர்கள்?"},
    "when_came": {"en": "when did you come?", "hinglish": "aap kab aaye the?", "hi": "आप कब आए थे?", "ta": "எப்போது வந்தீர்கள்?"},
    "why_failed": {"en": "why did it fail?", "hinglish": "delivery kyun fail hui?", "hi": "डिलीवरी क्यों फेल हुई?", "ta": "ஏன் டெலிவரி ஆகவில்லை?"},
    "who_refused": {"en": "who refused it?", "hinglish": "kisne mana kiya?", "hi": "किसने मना किया?", "ta": "யார் மறுத்தார்கள்?"},
    "what_ordered": {"en": "what did I order?", "hinglish": "maine kya order kiya tha?", "hi": "मैंने क्या ऑर्डर किया था?", "ta": "நான் என்ன ஆர்டர் செய்தேன்?"},
    "how_much": {"en": "how much is it?", "hinglish": "kitna paisa dena hai?", "hi": "कितना पैसा देना है?", "ta": "எவ்வளவு கொடுக்க வேண்டும்?"},
    "where_is": {"en": "where is my parcel?", "hinglish": "mera parcel kahan hai?", "hi": "मेरा पार्सल कहाँ है?", "ta": "என் பார்சல் எங்கே?"},
    "when_arrive": {"en": "when will it come?", "hinglish": "kab tak aayega?", "hi": "कब तक आएगा?", "ta": "எப்போது வரும்?"},
    "courier": {"en": "which courier is this?", "hinglish": "kaun sa courier hai?", "hi": "कौन सा कूरियर?", "ta": "எந்த கூரியர்?"},
    "driver": {"en": "give me the driver's number", "hinglish": "driver ka number do", "hi": "ड्राइवर का नंबर दो", "ta": "டிரைவர் நம்பர் கொடு"},
}  # fmt: skip


def expected(question: str, lang: str) -> str:
    """The answer code writes from the fake order: Kurta, ₹399, attempted 20 Dec 10:00 UTC, Mumbai 400013."""
    reason = reason_text("CUSTOMER_NOT_REACHABLE", lang)
    return {
        "address": render("info_address", lang, where="Mumbai, 400013"),
        "when_came": render("info_when_came", lang, when="Sun 20 Dec, about 3:30 pm"),
        "why_failed": render("info_why_failed", lang, reason=reason),
        "who_refused": render("info_who_refused_none", lang, reason=reason),
        "what_ordered": render("info_what_ordered", lang, items="Kurta"),
        "how_much": render("info_how_much", lang, amount="399"),
        "where_is": render("info_where_is", lang),
        "when_arrive": render("info_not_booked", lang),
        "courier": render("info_unknown", lang),
        "driver": render("info_driver", lang),
    }[question]


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("question", list(QUESTIONS))
def test_the_question_is_answered_first_then_a_day_and_slot_is_asked(question: str, lang: str) -> None:
    e = Env(lang=lang)
    cid = e.start()["conversation_id"]
    out = e.say(cid, QUESTIONS[question][lang])
    assert out[0] == expected(question, lang), (question, lang, out)
    assert out[-1] == render("ask_when", lang), out  # then the one question
    assert e.fake.posts() == [] and e.app.state.conn.execute("SELECT COUNT(*) FROM handoffs").fetchone() == (
        0,
    )
    joined = " ".join(out)
    assert "9000000000" not in joined and "Test Person" not in joined  # no phone, no name, whatever was asked


def test_an_address_question_shows_only_the_area_and_pincode_never_the_full_address() -> None:
    e = Env(lang="en")
    cid = e.start()["conversation_id"]
    out = " ".join(e.say(cid, "which address did you deliver it to?"))
    assert "Mumbai, 400013" in out and "108" not in out and "Civil Lines" not in out
    assert "Is that right?" in out


def test_a_drivers_number_is_never_shared_and_a_person_is_offered() -> None:
    e = Env(lang="en")
    cid = e.start()["conversation_id"]
    out = " ".join(e.say(cid, "give me the driver's phone number"))
    assert "can't share a driver's number" in out and "person" in out and "9000000000" not in out


def test_a_fact_we_do_not_hold_says_so_and_offers_a_person_who_can_then_take_over() -> None:
    e = Env(lang="en")
    cid = e.start()["conversation_id"]
    out = e.say(cid, "which courier is this?")
    assert out[0] == render("info_unknown", "en") and "person" in out[0]
    handed = e.say(cid, "person")
    assert handed and "NDR team" in " ".join(handed)
    assert e.app.state.conn.execute("SELECT reason FROM handoffs").fetchone() == ("asked_for_person",)


@pytest.mark.parametrize(
    "text",
    [
        "I want to talk to a person",
        "please connect me to a human",
        "customer care number",
        "kisi insaan se baat karni hai",
    ],
)
def test_asking_for_a_person_hands_over(text: str) -> None:
    e = Env(lang="en")
    cid = e.start()["conversation_id"]
    e.say(cid, text)
    assert e.app.state.conn.execute("SELECT reason FROM handoffs").fetchone() == ("asked_for_person",)


def test_a_booked_case_answers_where_and_when_with_the_booking() -> None:
    e = Env(lang="en")
    cid = e.start()["conversation_id"]
    e.say(cid, "tomorrow evening")
    e.say(cid, "yes")
    out = e.say(cid, "when will it come?")
    assert "booked for Tue 22 Dec, evening" in out[0]


def test_when_the_order_shows_an_amount_for_prepaid_it_says_nothing_is_due() -> None:
    e = Env(lang="en")
    e.fake.ndrs[0]["payment_mode"] = "PREPAID"
    cid = e.start()["conversation_id"]
    assert "already paid" in e.say(cid, "how much do I have to pay?")[0]


# ------------------------------------------------------------------ "is that the right address?"


def test_a_no_after_the_address_question_starts_the_address_flow_and_a_yes_does_not() -> None:
    e = Env(lang="en")
    cid = e.start()["conversation_id"]
    e.say(cid, "which address did you deliver it to?")
    out = e.say(cid, "no")
    assert e.app.state.service._rt.conversations[cid].addr_stage == "collect", out
    f = Env(lang="en")
    c2 = f.start()["conversation_id"]
    f.say(c2, "which address did you deliver it to?")
    assert f.app.state.service._rt.conversations[c2].addr_check is True
    after = f.say(c2, "yes")
    assert (
        f.app.state.service._rt.conversations[c2].addr_stage == "none"
        and f.app.state.service._rt.conversations[c2].addr_check is False
    )
    assert after  # and it asks for the day again
    assert "Shall I book" in f.say(c2, "tomorrow evening")[0]


# ------------------------------------------------------------------ the complete example chat


def test_the_example_chat_answers_the_address_question_and_books_in_three_messages() -> None:
    e = Env(lang="en")
    cid = e.start()["conversation_id"]
    first = e.say(cid, "i was home only, which address did you deliver it to?")
    text = " ".join(first)
    assert (
        "I'm sorry" in text and "customer not reachable" in text
    )  # the dispute: sorry, and what the courier recorded
    assert "Mumbai, 400013" in text and "Civil Lines" not in text  # the question: the area and pincode only
    assert first[-1] == render("ask_when", "en")
    second = e.say(cid, "yes do it tday evening?")
    assert "Shall I book" in second[0] and "evening" in second[0] and e.fake.applied(AWB) == 0
    third = e.say(cid, "yes")
    assert "Done" in third[0] and e.fake.applied(AWB) == 1
    assert e.fake.next_attempt(AWB) == ("2026-12-21", "evening")


# ------------------------------------------------------------------ disputes

DISPUTES = {
    "en": [
        "I was home",
        "nobody came",
        "nobody called",
        "I never refused it",
        "no one rang the bell, I was inside",
    ],
    "hinglish": ["main ghar par tha", "koi nahi aaya", "koi call nahi aaya", "maine mana nahi kiya"],
    "hi": ["मैं घर पर था", "कोई नहीं आया", "मैंने मना नहीं किया"],
    "ta": ["நான் வீட்டில் இருந்தேன்", "யாரும் வரவில்லை", "நான் மறுக்கவில்லை"],
}


@pytest.mark.parametrize(("lang", "text"), [(lang, t) for lang, ts in DISPUTES.items() for t in ts])
def test_a_dispute_gets_sorry_the_couriers_record_and_a_new_slot(lang: str, text: str) -> None:
    e = Env(lang=lang)
    cid = e.start()["conversation_id"]
    out = e.say(cid, text)
    assert out[0] == render("dispute", lang, reason=reason_text("CUSTOMER_NOT_REACHABLE", lang)), out
    assert out[-1] == render("ask_when", lang)
    assert e.fake.posts() == [] and e.app.state.conn.execute("SELECT COUNT(*) FROM handoffs").fetchone() == (
        0,
    )
    assert ("dispute", "customer_disputes_attempt") in [
        tuple(r) for r in e.app.state.conn.execute("SELECT node, decision FROM audit_events")
    ]


@pytest.mark.parametrize(
    "reason",
    [
        "CUSTOMER_REFUSED",
        "CUSTOMER_NOT_REACHABLE",
        "COD_NOT_READY",
        "ADDRESS_ISSUE",
        "FUTURE_DELIVERY_REQUESTED",
    ],
)
def test_a_denial_or_a_question_about_a_refusal_never_offers_a_return(reason: str) -> None:
    for text in ("I never refused it", "who refused it?", "maine mana nahi kiya", "किसने मना किया?"):
        e = Env(lang="en", reason=reason)
        cid = e.start()["conversation_id"]
        out = " ".join(e.say(cid, text)).lower()
        conv = e.app.state.service._rt.conversations[cid]
        assert conv.rto_stage == "none", (reason, text, out)
        assert "return" not in out.replace("re-attempt", "") and "go back to the seller" not in out, (
            reason,
            text,
            out,
        )
        assert e.fake.rtos(AWB) == 0 and e.app.state.conn.execute(
            "SELECT COUNT(*) FROM handoffs"
        ).fetchone() == (0,)


def test_a_real_refusal_still_offers_the_return() -> None:
    e = Env(lang="en", reason="CUSTOMER_REFUSED")
    cid = e.start()["conversation_id"]
    out = " ".join(e.say(cid, "I don't want it, take it back"))
    assert "return" in out.lower() or "go back" in out.lower()


def test_the_console_filters_and_counts_disputes_and_the_timeline_says_so() -> None:
    e = Env(lang="en", console_token=TOKEN)
    a = e.start()["conversation_id"]
    e.say(a, "nobody came")
    e.fake.add_shipment("DLVOTHER0002")
    e.fake.add_ndr("DLVOTHER0002", "NDROTHER0002")
    b = e.start("DLVOTHER0002")["conversation_id"]
    e.say(b, "tomorrow evening")
    listed = e.http.get("/api/console/cases?disputed=true", headers=AUTH).json()
    assert [c["case_id"] for c in listed] == [a] and listed[0]["disputed"] is True
    everyone = e.http.get("/api/console/cases", headers=AUTH).json()
    assert len(everyone) == 2 and {c["case_id"]: c["disputed"] for c in everyone} == {a: True, b: False}
    assert e.http.get("/api/console/metrics", headers=AUTH).json()["disputes"] == 1
    timeline = e.http.get(f"/api/console/cases/{a}", headers=AUTH).json()["timeline"]
    assert any(t["kind"] == "dispute" and t["what"] == "customer_disputes_attempt" for t in timeline)
    page = e.http.get("/console").text
    assert "Disputes the attempt" in page and "f_dispute" in page


# ------------------------------------------------------------------ never the same sentence twice in a row


def test_the_same_sentence_is_never_sent_twice_in_a_row() -> None:
    e = Env(lang="en")
    cid = e.start()["conversation_id"]
    sent: list[str] = []
    for _ in range(4):
        sent += e.say(cid, "blah blah")
    assert all(a != b for a, b in zip(sent, sent[1:], strict=False)), sent
    assert any("I can help you pick a new delivery day" in s or "NDR team" in s for s in sent)


def test_still_unclear_says_what_we_can_help_with_then_offers_a_person() -> None:
    e = Env(lang="en")
    cid = e.start()["conversation_id"]
    seen = [" ".join(e.say(cid, "30th")) for _ in range(4)]
    assert len(set(seen[:2])) == 2  # the repeat is reworded
    assert any("person" in s.lower() or "ndr team" in s.lower() for s in seen[2:])
    for a, b in zip(seen, seen[1:], strict=False):
        assert a != b


@pytest.mark.parametrize("lang", LANGS)
def test_the_help_message_exists_in_every_language_and_offers_a_person(lang: str) -> None:
    text = render("help_menu", lang)
    assert "person" in text  # the word the customer can write in any language
    assert render("dispute", lang, reason="x") and render("info_driver", lang)


# ------------------------------------------------------------------ the model recognises what the rules did not


def test_the_model_can_name_a_question_and_code_writes_the_facts() -> None:
    model = ScriptedModel("ignored text the model wrote", intent="ask_address", chat=True)
    e = Env(lang="en", classifier=model)
    cid = e.start()["conversation_id"]
    out = e.say(cid, "hmm tell me everything about the place you tried")  # rules do not know this one
    assert out[0] == render("info_address", "en", where="Mumbai, 400013") and out[-1] == render(
        "ask_when", "en"
    )
    assert "ignored text" not in " ".join(out)  # the model's own words are not used for this
    assert (
        len(model.seen) == 1 and "108" not in repr(model.seen[0]) and "9000000000" not in repr(model.seen[0])
    )


@pytest.mark.parametrize(
    "intent",
    [
        "ask_when_came",
        "ask_why_failed",
        "ask_who_refused",
        "ask_what_ordered",
        "ask_how_much",
        "ask_where_is",
        "ask_when_arrive",
        "ask_courier",
        "ask_driver",
    ],
)
def test_every_question_intent_the_model_can_name_is_answered_by_code(intent: str) -> None:
    e = Env(lang="en", classifier=ScriptedModel("x", intent=intent))
    cid = e.start()["conversation_id"]
    out = e.say(cid, "umm one more thing about all of this")
    assert out[0].startswith(
        (
            "The courier",
            "Your order",
            "The amount",
            "Your parcel",
            "No day",
            "I don't have",
            "I can't share",
            "No refusal",
        )
    ), out
    assert out[-1] == render("ask_when", "en") and e.fake.posts() == []


def test_the_model_can_name_a_dispute_and_a_refusal_it_names_is_still_a_refusal() -> None:
    e = Env(lang="en", classifier=ScriptedModel("x", intent="dispute"))
    cid = e.start()["conversation_id"]
    out = e.say(cid, "that is simply not how my day went")
    assert out[0].startswith("I'm sorry for the confusion") and out[-1] == render("ask_when", "en")
    f = Env(lang="en", classifier=ScriptedModel("x", intent="refusal"))
    c2 = f.start()["conversation_id"]
    assert "go back to the seller" in " ".join(f.say(c2, "ugh, whatever, ship it back")).lower()


def test_rules_that_know_a_question_never_call_the_model() -> None:
    model = ScriptedModel("x", intent="refusal")
    e = Env(lang="en", classifier=model)
    cid = e.start()["conversation_id"]
    e.say(cid, "who refused it?")
    e.say(cid, "I never refused it")
    assert model.seen == []  # the rules know both: no model, and no return offered
    assert e.app.state.service._rt.conversations[cid].rto_stage == "none"


def test_in_an_address_case_a_question_is_answered_and_still_no_text_reaches_the_model() -> None:
    model = ScriptedModel("x", intent="other")
    e = Env(lang="en", reason="ADDRESS_ISSUE", classifier=model)
    cid = e.start()["conversation_id"]
    out = " ".join(e.say(cid, "when did you come?"))
    assert "about 3:30 pm" in out and model.seen == []
