"""reply_policy in the real conversation: FREE, MIXED, FIXED, and each reason the model's text is dropped."""

from __future__ import annotations

import pytest

from app.config import Settings
from tests.fakes import ScriptedModel
from tests.integration.helpers import AWB, Env

CHAT = "what do you think about the weather today?"
UNCLEAR = "that thing from last week, you know"
FREE_TEXT = (
    "I'm the delivery assistant for Wakefit and this is a genuine message. Shall we pick a day for it?"
)
LINE = "Thanks for letting me know, happy to sort this out."
FIXED_CLARIFY = "did not understand"  # the fixed reply for an unclear message


def chat(model: ScriptedModel, lang: str = "en", reason: str = "CUSTOMER_NOT_REACHABLE") -> tuple[Env, str]:
    e = Env(lang=lang, reason=reason, classifier=model, free_replies=True)
    return e, e.start()["conversation_id"]


def policies(e: Env) -> list[str]:
    rows = e.app.state.conn.execute(
        "SELECT safe_details_json FROM audit_events WHERE decision = 'policy'"
    ).fetchall()
    return [r[0] for r in rows]


def test_free_the_model_writes_the_whole_reply_for_a_chat_message() -> None:
    e, cid = chat(ScriptedModel(FREE_TEXT, chat=True))
    assert e.say(cid, CHAT) == [FREE_TEXT]
    assert e.fake.posts() == [] and '"policy": "free"' in policies(e)[0]


def test_mixed_one_warm_line_from_the_model_then_the_fixed_question() -> None:
    e, cid = chat(ScriptedModel(LINE))
    out = e.say(cid, UNCLEAR)
    assert out[0].startswith(LINE) and "Which day and time slot" in out[0] and e.fake.posts() == []
    assert FIXED_CLARIFY not in out[0]  # the line replaced the apology; the question is the fixed one


def test_messages_the_rules_understand_never_reach_the_model_or_use_its_text() -> None:
    model = ScriptedModel(FREE_TEXT, chat=True)
    e, cid = chat(model)
    assert "Shall I book" in e.say(cid, "tomorrow evening")[0] and model.seen == []


BAD = {
    "a promise": "Don't worry, we will refund you if it fails. Shall we pick a day?",
    "an invented date": "We can come on 24 December. Shall we pick a day?",
    "a weekday": "We can come on Friday. Shall we pick a day?",
    "a booked claim": "Your delivery is booked already. Shall we pick a day?",
    "a link": "Details at https://shop.example/help. Shall we pick a day?",
    "the wrong language": "नमस्ते, मैं आपकी मदद करूँगा। कौन सा दिन ठीक रहेगा?",
    "no steer back": "I'm the delivery assistant and this is genuine.",
    "over 40 words": " ".join(["happy to help"] * 15) + " today?",
}


@pytest.mark.parametrize("why", list(BAD))
def test_an_unsafe_model_text_is_replaced_by_the_fixed_reply(why: str) -> None:
    e, cid = chat(ScriptedModel(BAD[why], chat=True))
    out = e.say(cid, CHAT)
    assert BAD[why] not in out[0] and FIXED_CLARIFY in out[0], why
    assert '"rejected": null' not in policies(e)[0]  # the reason is recorded, as a code and not as text


def test_a_mixed_line_that_asks_a_question_or_runs_on_is_dropped() -> None:
    for text in ("Happy to help. Which day?", "Happy to help. Really glad you wrote. Thanks a lot."):
        e, cid = chat(ScriptedModel(text))
        assert FIXED_CLARIFY in e.say(cid, UNCLEAR)[0]


def test_after_two_free_replies_in_a_row_the_fixed_question_comes_back() -> None:
    e, cid = chat(ScriptedModel(FREE_TEXT, chat=True))
    assert e.say(cid, CHAT) == [FREE_TEXT]
    second = e.say(cid, "and how is the traffic these days?")
    assert (
        len(second) == 1 and second[0].endswith(FREE_TEXT) and second[0] != FREE_TEXT
    )  # never the same sentence twice
    third = e.say(cid, "any thoughts on the cricket match?")
    assert third[0] != FREE_TEXT and "Which day and time slot" in third[0]
    fourth = e.say(cid, "ok and what about the news?")  # the fixed question broke the streak
    assert fourth == [FREE_TEXT] or fourth[0].endswith(FREE_TEXT)


def test_hindi_text_is_used_for_a_hindi_customer_and_english_is_not() -> None:
    hi = "नमस्ते, मैं स्वचालित डिलीवरी सहायक हूँ। क्या हम एक दिन तय करें?"
    e, cid = chat(ScriptedModel(hi, chat=True), lang="hi")
    assert e.say(cid, "मौसम कैसा रहेगा आजकल?") == [hi]
    e, cid = chat(ScriptedModel(FREE_TEXT, chat=True), lang="hi")
    assert FREE_TEXT not in e.say(cid, "मौसम कैसा रहेगा आजकल?")[0]


def test_telugu_and_an_address_case_stay_fixed() -> None:
    e, cid = chat(ScriptedModel(FREE_TEXT, chat=True), lang="te")
    assert FREE_TEXT not in e.say(cid, "హలో, మీరు ఎవరు?")[0]
    model = ScriptedModel(FREE_TEXT, chat=True)
    e, cid = chat(model, reason="ADDRESS_ISSUE")
    out = e.say(cid, CHAT)
    assert model.seen == [] and FREE_TEXT not in out[0]  # no customer text to the model, no text from it


def test_a_confirmation_a_return_and_a_stop_are_always_fixed() -> None:
    e, cid = chat(ScriptedModel(FREE_TEXT, chat=True), reason="CUSTOMER_REFUSED")
    assert FREE_TEXT not in e.say(cid, "I never ordered this")[0] and e.fake.rtos(AWB) == 0
    assert FREE_TEXT not in e.say(cid, "yes")[0] and e.fake.rtos(AWB) == 1
    e, cid = chat(ScriptedModel(FREE_TEXT, chat=True))
    assert FREE_TEXT not in e.say(cid, "STOP")[0]


def test_a_failed_model_call_uses_the_fixed_reply() -> None:
    e, cid = chat(ScriptedModel(FREE_TEXT, chat=True, status="timeout"))
    assert FIXED_CLARIFY in e.say(cid, CHAT)[0]


def test_the_model_is_told_which_question_is_pending_even_for_the_first_message_and_after_a_free_reply() -> (
    None
):
    m = ScriptedModel(FREE_TEXT, chat=True)
    e, cid = chat(m)
    e.say(cid, CHAT)
    e.say(cid, "and how is the traffic these days?")
    first, second = (str(r.case.last_question) for r in m.seen)  # type: ignore[attr-defined]
    assert first == "which day and slot" and second == "which day and slot"  # never "none"
    cod = ScriptedModel(FREE_TEXT, chat=True)
    e2, c2 = chat(cod, reason="COD_NOT_READY")
    e2.say(c2, CHAT)
    assert cod.seen[0].case.last_question == "pay online instead"  # type: ignore[attr-defined]


def test_free_replies_are_off_by_default_a_chat_gets_a_warm_line_and_the_fixed_question() -> None:
    e = Env(lang="en", classifier=ScriptedModel(FREE_TEXT, chat=True))  # FREE_REPLIES not set
    out = e.say(e.start()["conversation_id"], CHAT)
    assert (
        out and out[0] != FREE_TEXT and "Which day and time slot" in out[0]
    )  # never the model's whole reply
    assert Settings().free_replies is False


def test_free_replies_can_be_switched_on_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FREE_REPLIES", "true")
    assert Settings.from_env().free_replies is True
    monkeypatch.setenv("FREE_REPLIES", "no")
    assert Settings.from_env().free_replies is False
