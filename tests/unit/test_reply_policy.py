"""reply_policy: who writes the reply, and every reason the model's text is thrown away."""

from __future__ import annotations

import pytest

from app.agent.reply_policy import Policy, choose, reject_reason


def pick(key: str = "clarify", **kw: object) -> Policy:
    args: dict[str, object] = dict(
        has_text=True,
        chat=False,
        language="en",
        address_case=False,
        free_streak=0,
        repeated=False,
        free_allowed=True,
    )
    args.update(kw)
    return choose(key, **args)  # type: ignore[arg-type]


def test_free_for_chat_mixed_for_an_unclear_message_fixed_for_everything_else() -> None:
    assert pick(chat=True) is Policy.FREE
    assert pick() is Policy.MIXED
    assert pick("ask_slot") is Policy.MIXED
    fixed = ("confirm", "done", "propose", "propose_rto", "rto_done", "opt_out", "no_concession", "handoff")
    fixed += ("ask_address", "confirm_address", "propose_prepaid", "pay_done", "bad_pincode")
    for key in fixed:
        assert pick(key, chat=True) is Policy.FIXED, key


def test_address_cases_no_text_repeats_and_other_languages_are_always_fixed() -> None:
    assert pick(address_case=True, chat=True) is Policy.FIXED
    assert pick(has_text=False) is Policy.FIXED
    assert pick(repeated=True) is Policy.FIXED
    assert pick(language="te") is Policy.FIXED and pick(language="kn") is Policy.FIXED
    assert pick(language=None) is Policy.MIXED and pick(language="ta") is Policy.MIXED


def test_after_two_free_replies_in_a_row_the_fixed_question_is_used() -> None:
    assert pick(chat=True, free_streak=1) is Policy.FREE
    assert pick(chat=True, free_streak=2) is Policy.FIXED  # the fixed question comes back


GOOD_FREE = "I'm the delivery assistant for your order. Happy to help, can we pick a day for it?"
GOOD_LINE = "Thanks for letting me know, happy to help with this."


def test_good_text_passes_in_its_own_shape_only() -> None:
    assert reject_reason(GOOD_FREE, "en", Policy.FREE) is None
    assert reject_reason(GOOD_LINE, "en", Policy.MIXED) is None
    assert (
        reject_reason(GOOD_LINE, "en", Policy.FREE) == "no_steer_back"
    )  # a free reply ends with the question
    assert (
        reject_reason(GOOD_FREE, "en", Policy.MIXED) == "not_one_line"
    )  # code adds the question, not the model


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("We will refund you fully, can we pick a day?", "money"),
        ("You will get a discount, which day suits you?", "promise"),
        ("Delivery is free for you, which day suits you?", "promise"),
        ("We can guarantee a visit, which day suits you?", "promise"),
        ("I can deliver on 24 December, does that work?", "digit"),
        ("Pay Rs 399 at the door, which day?", "money"),
        ("Happy to deliver tomorrow, which slot?", "date_word"),
        ("We can come on Friday, which slot?", "date_word"),
        ("Your order is booked, which slot?", "done_claim"),
        ("All done, which slot suits you?", "done_claim"),
        ("It is confirmed for you, which slot?", "done_claim"),
        ("Pay here https://pay.example/x, which slot?", "link"),
        ("Visit shop.com for help, which slot?", "link"),
        ("Please share your address, which slot?", "asks_pii"),
        ("What is your phone number?", "asks_pii"),
        ("Hello {name}, which slot?", "braces"),
        ("   ", "empty"),
        ("word " * 41 + "?", "too_long"),
    ],
)
def test_each_unsafe_text_is_rejected_for_its_reason(text: str, why: str) -> None:
    assert reject_reason(text, "en", Policy.FREE) == why


def test_forty_words_pass_forty_one_do_not() -> None:
    assert reject_reason(" ".join(["happy"] * 39) + " help?", "en", Policy.FREE) is None
    assert reject_reason(" ".join(["happy"] * 40) + " help?", "en", Policy.FREE) == "too_long"


@pytest.mark.parametrize(
    ("text", "lang", "ok"),
    [
        ("नमस्ते, मैं स्वचालित डिलीवरी सहायक हूँ, कौन सा दिन ठीक रहेगा?", "hi", True),
        ("Hello, I am here to help, which day suits you?", "hi", False),  # English for a Hindi customer
        ("வணக்கம், நான் தானியங்கி டெலிவரி உதவியாளர், எந்த நாள் வசதி?", "ta", True),
        ("नमस्ते, मैं मदद करूँगा, कौन सा दिन ठीक रहेगा?", "ta", False),
        ("Namaste, main automated delivery assistant hoon, kaunsa din theek rahega?", "hinglish", True),
        ("नमस्ते, मैं मदद करूँगा, कौन सा दिन ठीक रहेगा?", "en", False),  # Devanagari for an English customer
    ],
)
def test_the_text_must_be_in_the_customers_language(text: str, lang: str, ok: bool) -> None:
    assert (reject_reason(text, lang, Policy.FREE) is None) is ok


@pytest.mark.parametrize(
    "text",
    ["हम आपको रिफंड देंगे, कौन सा दिन ठीक रहेगा?", "ऑर्डर बुक हो गया है, कौन सा दिन ठीक रहेगा?",
     "தள்ளுபடி தருவோம், எந்த நாள் வசதி?", "ஆர்டர் முடிந்தது, எந்த நாள் வசதி?"],
)  # fmt: skip
def test_hindi_and_tamil_promises_and_done_claims_are_rejected(text: str) -> None:
    lang = "ta" if text[0] in "தஆ" else "hi"
    assert reject_reason(text, lang, Policy.FREE) in ("promise", "done_claim")


def test_with_free_replies_off_a_chat_is_never_free() -> None:
    assert pick(chat=True, free_allowed=False) is Policy.MIXED  # a warm line, then the fixed question
    assert pick("offer_prepaid", chat=True, free_allowed=False) is Policy.FIXED
