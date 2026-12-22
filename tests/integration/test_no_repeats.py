"""The same question is never sent twice in a row word for word: the second time it is shorter, and the
third time a person takes over."""

from __future__ import annotations

import pytest

from tests.integration.helpers import AWB, Env

NOISE = {"en": "can i pay via upi?", "hinglish": "kya upi se de sakta hoon?", "hi": "क्या मैं upi से दे सकता हूँ?",
         "ta": "upi மூலம் கட்டலாமா?"}  # fmt: skip


@pytest.mark.parametrize("lang", ["en", "hinglish", "hi", "ta"])
def test_a_question_instead_of_yes_or_no_is_not_answered_with_the_same_sentence(lang: str) -> None:
    env = Env(lang=lang, reason="COD_NOT_READY")
    cid = env.start()["conversation_id"]
    env.say(
        cid, {"en": "I have no cash", "hinglish": "cash nahi hai", "hi": "कैश नहीं है", "ta": "பணம் இல்லை"}[lang]
    )
    first = env.say(cid, NOISE[lang])[0]  # a choice: asks for the yes
    second = env.say(cid, NOISE[lang])[0]
    assert first and second and first != second
    assert len(second) < len(first)  # shorter, not the full sentence again
    assert env.fake.posts("payment") == []  # nothing written without a yes
    third = env.say(cid, NOISE[lang])[0]
    assert third not in (first, second)  # then the desk takes over
    assert env.fake.posts("payment") == []


def test_the_yes_still_works_after_a_reworded_question() -> None:
    env = Env(lang="en", reason="COD_NOT_READY")
    cid = env.start()["conversation_id"]
    env.say(cid, "I have no cash")
    env.say(cid, "can i pay via upi?")
    env.say(cid, "can i pay via upi?")
    assert "set to prepaid" in env.say(cid, "yes")[0]
    assert env.fake.prepaid_switches(AWB) == 1
