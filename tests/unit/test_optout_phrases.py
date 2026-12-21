"""Opt-out wording. Three groups that must never blur: STOP in every form, anger, and "not sure".

The deterministic detector is the legal floor: it works offline, costs nothing and is testable. It
is deliberately NOT grown further; anything fuzzier belongs to a classifier that can only escalate.
"""

from __future__ import annotations

import pytest

from app.agent.resolve.intent import detect_opt_out

# "Don't message me" in the test languages (English, Hinglish, Hindi, Tamil first).
DONT_MESSAGE = {
    "en": [
        "STOP",
        "stop",
        "Stop.",
        "UNSUBSCRIBE",
        "Don't message me",
        "do not message me",
        "Dont message me",
        "don't msg me",
        "don't text me",
        "do not send me messages",
        "no more messages please",
        "I don't want any messages",
        "stop messaging me",
        "please stop calling me",
        "never text me",
        "remove my number",
        "You idiots, stop calling me",
    ],
    "hinglish": [
        "stop bhejna band karo",
        "mujhe message mat karo",
        "message mat bhejo",
        "mujhe messages nahi chahiye",
        "msg mat karo",
        "call mat karo",
        "whatsapp mat karo",
    ],
    "hi": ["मुझे मैसेज मत करो", "मुझे संदेश मत भेजो", "मैसेज मत भेजो", "मुझे मैसेज नहीं चाहिए", "संदेश भेजना बंद करो"],
    "ta": [
        "எனக்கு மெசேஜ் அனுப்பாதீர்கள்",
        "செய்தி அனுப்பாதீங்க",
        "எனக்கு மெசேஜ் வேண்டாம்",
        "மெசேஜ் பண்ணாதீங்க",
        "செய்தி அனுப்புவதை நிறுத்துங்கள்",
    ],
}
NATIVE_CHECK = {
    "te": ["నాకు మెసేజ్ చేయకండి", "సందేశాలు పంపకండి", "నాకు మెసేజ్‌లు వద్దు", "మెసేజ్‌లు ఆపండి"],
    "kn": ["ನನಗೆ ಮೆಸೇಜ್ ಮಾಡಬೇಡಿ", "ಸಂದೇಶ ಕಳುಹಿಸಬೇಡಿ", "ನನಗೆ ಮೆಸೇಜ್ ಬೇಡ", "ಸಂದೇಶ ಕಳುಹಿಸುವುದನ್ನು ನಿಲ್ಲಿಸಿ"],
}
# Anger and annoyance: the sample file labels these close_politely, never opt_out.
ANGER = [
    "stop wasting my time",
    "You people are useless idiots, stop wasting my time",
    "This is the worst company, go to hell",
    "तुम लोग बेकार हो, परेशान मत करो।",
    "நீங்கள் பயனற்றவர்கள், தொல்லை செய்யாதீர்கள்.",
    "Tum log bekaar ho, dimaag mat khao",
    "Pagal ho kya, baar baar message kyun",
    "don't bother me",
    "do not disturb me",
]
NOT_A_STOP = [
    "kal shaam ko aana",
    "phone band tha, kal bhej do",
    "Haan sahi hai",
    "Don't call before 6, come in the evening",
    "",
]
NOT_SURE = [
    "please stop",
    "band karo",
    "mat bhejo",
    "don't stop the messages",
    "Don't message me tomorrow",
    "kal call mat karna",
    "परेशान मत करो",
]


@pytest.mark.parametrize(("lang", "text"), [(lang, t) for lang, xs in DONT_MESSAGE.items() for t in xs])
def test_dont_message_me_opts_out_in_every_test_language(lang: str, text: str) -> None:
    assert detect_opt_out(text)[0] == "opt_out", (lang, text)


@pytest.mark.native_check
@pytest.mark.parametrize(("lang", "text"), [(lang, t) for lang, xs in NATIVE_CHECK.items() for t in xs])
def test_telugu_and_kannada_forms_opt_out(lang: str, text: str) -> None:
    assert detect_opt_out(text)[0] == "opt_out", (lang, text)


@pytest.mark.parametrize("text", ANGER)
def test_anger_is_never_an_opt_out(text: str) -> None:
    assert detect_opt_out(text)[0] != "opt_out", text


@pytest.mark.parametrize("text", NOT_A_STOP)
def test_ordinary_messages_are_not_an_opt_out(text: str) -> None:
    assert detect_opt_out(text)[0] == "none", text


@pytest.mark.parametrize("text", NOT_SURE)
def test_when_it_is_genuinely_unclear_a_person_decides(text: str) -> None:
    assert detect_opt_out(text)[0] == "unknown", text


def test_the_word_stop_inside_another_word_is_not_stop() -> None:
    for text in ("stopping by tomorrow", "bus stop pe milunga", "non-stop calls aa rahe hain"):
        assert detect_opt_out(text)[0] != "opt_out", text
