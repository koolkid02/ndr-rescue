"""Slots are morning, afternoon or evening. Anything else is unknown."""

from __future__ import annotations

import pytest

from app.agent.resolve.slots import resolve_slot


@pytest.mark.parametrize(
    ("text", "slot"),
    [
        ("morning please", "morning"),
        ("kal subah bhej do", "morning"),
        ("in the afternoon", "afternoon"),
        ("dopahar ko aana", "afternoon"),
        ("evening mein aao", "evening"),
        ("shaam ko", "evening"),
        ("सुबह", "morning"),
        ("दोपहर में", "afternoon"),
        ("शाम को भेज दीजिए", "evening"),
        ("காலை", "morning"),
        ("காலையில் வாருங்கள்", "morning"),  # suffix attached
        ("மதியம்", "afternoon"),
        ("மாலை வாருங்கள்", "evening"),
        ("மாலையில்", "evening"),
    ],
)
def test_slot_words(text: str, slot: str) -> None:
    assert resolve_slot(text).value == slot


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("5 baje aana", "no_slot"),  # a clock time is not guessed into a slot
        ("anytime", "no_slot"),
        ("morning or evening", "multiple_slots"),
        ("subah ya shaam", "multiple_slots"),
        ("raat ko aana", "slot_not_offered"),
        ("tonight at night", "slot_not_offered"),
        ("இரவு வாருங்கள்", "slot_not_offered"),
        ("", "no_slot"),
    ],
)
def test_slot_unknown(text: str, reason: str) -> None:
    r = resolve_slot(text)
    assert r.value == "unknown" and r.reason == reason


def test_night_does_not_hide_a_real_slot() -> None:
    assert resolve_slot("raat nahi, shaam ko").value == "evening"
