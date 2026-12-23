"""Fixed replies (no model) for hello, who are you, are you a bot and is this a scam, in four languages and in
address cases; complaints get an apology and the question again; only insults go to the desk; a refund
request alone never offers a return."""

from __future__ import annotations

import pytest

from tests.fakes import ScriptedModel
from tests.integration.helpers import AWB, Env

# kind -> language -> (what the customer writes, a word the fixed reply must hold)
SAYS = {
    "hello": {
        "en": ("Hello", "automated"), "hinglish": ("Namaste", "automated"),
        "hi": ("नमस्ते", "स्वचालित"), "ta": ("வணக்கம்", "தானியங்கி"),
    },
    "who": {
        "en": ("who are you?", "automated"), "hinglish": ("aap kaun ho?", "automated"),
        "hi": ("आप कौन हैं?", "स्वचालित"), "ta": ("நீங்கள் யார்?", "தானியங்கி"),
    },
    "bot": {
        "en": ("are you a bot?", "automated assistant"),
        "hinglish": ("kya aap bot ho?", "automated assistant"),
        "hi": ("क्या आप बॉट हैं?", "स्वचालित सहायक"), "ta": ("நீங்கள் ரோபோவா?", "தானியங்கி உதவியாளர்"),
    },
    "scam": {
        "en": ("is this a scam?", "genuine"), "hinglish": ("yeh fraud toh nahi hai?", "asli"),
        "hi": ("क्या यह धोखा है?", "असली"), "ta": ("இது மோசடியா?", "உண்மையான"),
    },
}  # fmt: skip
CASES = [(k, lang, *v) for k, per in SAYS.items() for lang, v in per.items()]


@pytest.mark.parametrize(("kind", "lang", "text", "word"), CASES)
def test_the_fixed_reply_needs_no_model_and_asks_the_pending_question_again(
    kind: str, lang: str, text: str, word: str
) -> None:
    model = ScriptedModel("never used", chat=True)
    e = Env(lang=lang, classifier=model, free_replies=True)
    cid = e.start()["conversation_id"]
    out = e.say(cid, text)
    assert model.seen == [], "the rules know this one: Gemini must not be called"
    from app.messages.templates import render

    assert len(out) == 2 and word in out[0], out  # the fixed answer, then the pending question in full
    assert out[1] == render("ask_when", lang, start="today") and e.fake.posts() == []


@pytest.mark.parametrize("lang", ["en", "hinglish", "hi", "ta"])
def test_in_an_address_case_the_fixed_reply_comes_with_the_address_question_and_no_model(lang: str) -> None:
    model = ScriptedModel("never used", chat=True)
    e = Env(lang=lang, reason="ADDRESS_ISSUE", classifier=model, free_replies=True)
    cid = e.start()["conversation_id"]
    out = e.say(cid, SAYS["who"][lang][0])
    assert model.seen == [] and out and SAYS["who"][lang][1] in out[0]
    assert "108, Civil Lines" in " ".join(out)  # the address question is asked again
    assert e.fake.posts() == []


def test_a_complaint_gets_an_apology_and_the_question_and_does_not_go_to_the_desk() -> None:
    e = Env(lang="en", classifier=ScriptedModel("x", intent="complaint", chat=True))
    cid = e.start()["conversation_id"]
    out = e.say(cid, "your service has been really annoying, third time you called")
    assert "sorry" in out[0].lower() and "Which day and time slot" in out[1]
    assert list(e.app.state.conn.execute("SELECT reason FROM handoffs")) == []
    assert "Shall I book" in e.say(cid, "tomorrow evening")[0]  # and the conversation carries on


def test_only_insults_go_to_the_desk() -> None:
    e = Env(lang="en", classifier=ScriptedModel("x", intent="abuse"))
    cid = e.start()["conversation_id"]
    e.say(cid, "you are all useless idiots")
    assert [r[0] for r in e.app.state.conn.execute("SELECT reason FROM handoffs")] == ["abuse"]


def test_a_refund_request_alone_never_offers_a_return() -> None:
    for model in (None, ScriptedModel("x", intent="refusal")):
        e = Env(lang="en", reason="CUSTOMER_REFUSED", classifier=model)
        cid = e.start()["conversation_id"]
        out = " ".join(e.say(cid, "I want a refund please"))
        assert "can't arrange" in out and "Which day and time slot" in out, out
        assert "return" not in out.lower() and "go back" not in out.lower()
        assert e.fake.rtos(AWB) == 0 and e.fake.posts() == []


def test_a_refusal_with_a_refund_still_offers_the_return() -> None:
    e = Env(lang="en", reason="CUSTOMER_REFUSED")
    cid = e.start()["conversation_id"]
    out = " ".join(e.say(cid, "I don't want it, give me a refund"))
    assert "go back to the seller" in out and e.fake.rtos(AWB) == 0  # proposed, written only on a yes
