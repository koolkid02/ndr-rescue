"""Hard rule 2: judge intent, not the word. Unclear means unknown."""

from __future__ import annotations

import pytest

from app.agent.resolve.intent import detect_confirmation, detect_opt_out


@pytest.mark.parametrize(
    "text",
    [
        "STOP",
        "stop",
        "Stop.",
        "stop!!",
        "UNSUBSCRIBE",
        "stop bhejna band karo",  # the canonical example
        "stop messaging me",
        "please stop calling me",
        "do not message me again",
        "don't contact me",
        "never text me",
        "message mat bhejo",
        "whatsapp mat karo",
        "remove my number",
        "You idiots, stop calling me",  # anger and an opt-out: honour the opt-out
        "मैसेज मत भेजो",
        "संदेश भेजना बंद करो",
        "செய்தி அனுப்புவதை நிறுத்துங்கள்",
    ],
)
def test_opt_out(text: str) -> None:
    assert detect_opt_out(text)[0] == "opt_out", text


@pytest.mark.parametrize(
    "text",
    [
        "stop wasting my time",  # anger, not an opt-out
        "You people are useless idiots, stop wasting my time",
        "phone band tha, kal bhej do",  # "band" meaning switched off
        "Pagal ho kya, baar baar message kyun",
        "Don't call before 6, come in the evening",
        "message me the slot",
        "Haan sahi hai",
        "",
        "stopping by tomorrow",
    ],
)
def test_not_an_opt_out(text: str) -> None:
    assert detect_opt_out(text)[0] == "none", text


@pytest.mark.parametrize("text", ["please stop", "band karo", "don't stop the messages", "mat bhejo"])
def test_unclear_opt_out_is_unknown(text: str) -> None:
    assert detect_opt_out(text)[0] == "unknown", text


@pytest.mark.parametrize(
    "text",
    ["Haan sahi hai", "Yes, correct", "yes", "ok", "theek hai", "हाँ सही है", "ஆம், சரி", "👍", "Bilkul"],
)
def test_confirmation_yes(text: str) -> None:
    assert detect_confirmation(text)[0] == "yes", text


@pytest.mark.parametrize(
    "text",
    [
        "Nahi, galat hai",
        "No",
        "wrong",
        "sahi nahi hai",
        "theek nahi hai",
        "not correct",
        "नहीं",
        "இல்லை",
        "தவறு",
    ],
)
def test_confirmation_no(text: str) -> None:
    assert detect_confirmation(text)[0] == "no", text


@pytest.mark.parametrize(
    "text",
    ["Sorry, 411021 hai", "kal nahi aaya tha", "hello", "yes but the pincode is wrong", ""],
)
def test_confirmation_unknown(text: str) -> None:
    assert detect_confirmation(text)[0] == "unknown", text
