"""Fixed sentences: every key in every language, same placeholders, and never a promise."""

from __future__ import annotations

import string
from datetime import date

import pytest

from app.messages.templates import LANGS, SLOT_WORDS, T, fmt_date, render

FIELDS = {
    "brand": "Wakefit", "item": "Kurta", "amount": "399", "date": "Tue 22 Dec", "slot": "evening",
    "address": "Flat 12, Gandhi Nagar, 560038", "missing": "pincode|landmark",
    "reason": "cash was not ready", "where": "Mumbai, 400013", "items": "Kurta",
    "when": "Sun 20 Dec, about 3:30 pm",
}  # fmt: skip
PROMISES = (
    "refund", "discount", "free", "cashback", "offer", "compensat", "waive",  # English and Hinglish
    "रिफंड", "छूट", "मुफ्त", "मुफ़्त", "डिस्काउंट",  # Hindi
    "தள்ளுபடி", "இலவசம்", "பணம் திரும்ப",  # Tamil
)  # fmt: skip


def _fields(sentence: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(sentence) if name}


@pytest.mark.parametrize("key", sorted(T))
def test_every_key_exists_in_every_language_with_the_same_placeholders(key: str) -> None:
    assert set(T[key]) == set(LANGS)
    assert len({frozenset(_fields(T[key][lang])) for lang in LANGS}) == 1, key


@pytest.mark.parametrize("key", sorted(T))
@pytest.mark.parametrize("lang", LANGS)
def test_each_sentence_fills_in_without_leftovers(key: str, lang: str) -> None:
    out = render(key, lang, **FIELDS)  # type: ignore[arg-type]
    assert "{" not in out and "}" not in out and out.strip()


@pytest.mark.parametrize("key", sorted(T))
@pytest.mark.parametrize("lang", LANGS)
def test_no_sentence_promises_a_refund_discount_or_free_delivery(key: str, lang: str) -> None:
    text = T[key][lang].lower()
    assert not [w for w in PROMISES if w in text]


def test_the_opening_states_brand_item_and_amount_in_every_language() -> None:
    for key in ("open_reach", "open_future", "open_other", "open_address"):
        for lang in LANGS:
            out = render(key, lang, **FIELDS)  # type: ignore[arg-type]
            assert "Wakefit" in out and "Kurta" in out and "₹399" in out


def test_unknown_language_is_bilingual_and_telugu_kannada_fall_back_to_english() -> None:
    both = render("ask_slot", None)
    assert T["ask_slot"]["en"] in both and T["ask_slot"]["hinglish"] in both
    assert render("ask_slot", "te") == render("ask_slot", "en") == render("ask_slot", "kn")


def test_slots_are_said_in_the_customers_language() -> None:
    assert "शाम" in render("confirm", "hi", date="Tue 22 Dec", slot="evening")
    assert "மாலை" in render("done", "ta", date="Tue 22 Dec", slot="evening")
    assert set(SLOT_WORDS) == set(LANGS)


def test_dates_are_unambiguous_and_the_same_in_every_language() -> None:
    assert fmt_date(date(2026, 12, 22)) == "Tue 22 Dec"
    assert fmt_date(date(2026, 12, 27)) == "Sun 27 Dec"
