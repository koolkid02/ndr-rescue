"""A request for a refund, discount or free delivery gets "we can't do that here" and then the question
again; "y" counts as yes."""

from __future__ import annotations

import pytest

from tests.integration.helpers import AWB, Env

ASKS = {"en": "can I get a refund?", "hinglish": "kya mujhe discount milega", "hi": "पैसे वापस चाहिए",
        "ta": "தள்ளுபடி கிடைக்குமா"}  # fmt: skip
CANT = {"en": "can't arrange that here", "hinglish": "yahan nahi kar sakta", "hi": "यहाँ नहीं कर सकता",
        "ta": "இங்கே என்னால் செய்ய முடியாது"}  # fmt: skip
SLOT = {"en": "tomorrow evening", "hinglish": "kal shaam", "hi": "कल शाम", "ta": "நாளை மாலை"}
FORBIDDEN = ("refund", "discount", "free", "cashback", "waive", "रिफंड", "छूट", "मुफ्त", "தள்ளுபடி", "இலவச")


@pytest.mark.parametrize("lang", ["en", "hinglish", "hi", "ta"])
def test_a_concession_request_gets_no_then_the_pending_question_again(lang: str) -> None:
    env = Env(lang=lang)
    cid = env.start()["conversation_id"]
    env.say(cid, SLOT[lang])  # now asked: shall I book it?
    out = " ".join(env.say(cid, ASKS[lang]))
    assert CANT[lang] in out
    assert {"en": "Shall I book", "hinglish": "book kar doon", "hi": "बुक कर दूँ", "ta": "பதிவு செய்யட்டுமா"}[
        lang
    ] in out
    assert not any(w in out.lower() for w in FORBIDDEN)  # never repeats or promises it
    assert env.fake.posts() == []  # nothing written


def test_in_the_payment_stage_the_prepaid_question_comes_back() -> None:
    env = Env(lang="en", reason="COD_NOT_READY")
    cid = env.start()["conversation_id"]
    out = " ".join(env.say(cid, "give me a discount and I will pay online"))
    assert "can't arrange that here" in out and "prepaid" in out
    assert env.fake.prepaid_switches(AWB) == 0


def test_a_discount_request_first_thing_gets_no_then_a_new_day_or_a_return() -> None:
    env = Env(lang="en")
    cid = env.start()["conversation_id"]
    out = " ".join(env.say(cid, "free delivery please?"))
    assert "can't arrange that here" in out and "another day" in out and "free" not in out.lower()


def test_a_refund_request_first_thing_gets_no_and_the_day_question_never_a_return() -> None:
    env = Env(lang="en")
    cid = env.start()["conversation_id"]
    out = " ".join(env.say(cid, "I want my money back"))
    assert "can't arrange that here" in out and "Which day" in out and "return" not in out.lower()


@pytest.mark.parametrize("flow", ["booking", "prepaid"])
def test_y_is_a_yes(flow: str) -> None:
    if flow == "booking":
        env = Env(lang="en")
        cid = env.start()["conversation_id"]
        env.say(cid, "tomorrow evening")
        env.say(cid, "y")
        assert env.fake.next_attempt(AWB) == ("2026-12-22", "evening")
    else:
        env = Env(lang="en", reason="COD_NOT_READY")
        cid = env.start()["conversation_id"]
        env.say(cid, "UPI")
        env.say(cid, "Y")
        assert env.fake.prepaid_switches(AWB) == 1
