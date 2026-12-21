"""Hard rule 1: no phone numbers, names or addresses survive the guard."""

from __future__ import annotations

import logging

import pytest

from app.privacy.masker import mask, mask_turn
from app.privacy.safe_text import SafeText
from tests.fixtures.pii_cases import CUSTOMER, MAIN, MESSY, Case


def _check(case: Case) -> None:
    result = mask_turn([case.text], CUSTOMER)
    out = str(result.messages[0].text)
    for secret in case.secrets:
        assert secret not in out, f"{case.id}: {secret!r} survived: {out!r}"
    for placeholder in case.placeholders:
        assert placeholder in out, f"{case.id}: {placeholder} missing: {out!r}"
    assert type(result.messages[0].text) is SafeText
    # decisions are loggable: they name types and rules, never values
    logged = repr(result.decisions)
    for secret in case.secrets:
        assert secret not in logged


@pytest.mark.parametrize("case", MAIN, ids=lambda c: c.id)
def test_planted_pii_is_masked(case: Case) -> None:
    _check(case)


@pytest.mark.parametrize("case", MESSY, ids=lambda c: c.id)
def test_messy_typed_addresses_are_masked(case: Case) -> None:
    _check(case)


def test_decisions_explain_each_detection() -> None:
    result = mask_turn(["call 9876543210, near SBI ATM"], None)
    got = {(d.type, d.rule_id, d.detector) for d in result.decisions}
    assert ("PHONE_NUMBER", "PH-IN-01", "regex") in got
    assert ("LANDMARK", "LM-PREFIX-01", "rules") in got


def test_customer_name_from_order_record_any_case_and_part() -> None:
    for text in ("kavya sharma", "KAVYA", "Sharma ji ko dena", "kavya ka parcel"):
        out = str(mask(text, CUSTOMER))
        assert "{name}" in out
        assert "kavya" not in out.lower() and "sharma" not in out.lower()


def test_weak_cue_leaves_ordinary_sentences_alone() -> None:
    assert str(mask("I am travelling, deliver tomorrow", None)) == "I am travelling, deliver tomorrow"


def test_clean_text_is_unchanged() -> None:
    for text in ("Haan sahi hai", "Yes, correct", "parso subah theek hai", "STOP", "நாளை மாலை வாருங்கள்."):
        assert str(mask(text, CUSTOMER)) == text


def test_dates_and_house_counts_are_not_over_masked() -> None:
    assert str(mask("deliver on 25/12 between 4 and 6", None)) == "deliver on 25/12 between 4 and 6"


def test_native_digits_equal_ascii_digits() -> None:
    assert "{phone}" in str(mask("९८७६५४३२१०", None))
    assert "{phone}" in str(mask("９８７６５４３２１０", None))  # full-width


def test_zero_width_characters_inside_a_number() -> None:
    assert "98765" not in str(mask("98765​43210", None))


@pytest.mark.parametrize(
    "turn",
    [
        ["98765", "43210"],
        ["98765 4", "3210"],
        ["my number is 98", "76", "54", "3210"],
        ["+91 98765", "43210 hai"],
        ["pincode 560", "038"],
    ],
)
def test_number_split_across_messages_is_masked(turn: list[str]) -> None:
    result = mask_turn(turn, None)
    joined = " ".join(str(m.text) for m in result.messages)
    assert not any(ch.isdigit() for ch in joined.replace("+91", "")) or "{" in joined
    for digits in ("98765", "43210", "3210", "560", "038"):
        assert digits not in joined


def test_split_number_gives_every_part_a_placeholder() -> None:
    result = mask_turn(["98765", "43210"], None)
    assert [str(m.text) for m in result.messages] == ["{phone}", "{phone}"]


def test_per_message_language() -> None:
    result = mask_turn(["Haan sahi hai", "மன்னிக்கவும்", "Yes, correct"], None)
    assert [m.language for m in result.messages] == ["hinglish", "ta", "en"]


def test_no_value_reaches_any_log(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    mask_turn(["Kavya Sharma 9876543210 ravi@okaxis Flat 302, near SBI ATM 560038"], CUSTOMER)
    for secret in ("Kavya", "9876543210", "ravi@okaxis", "302", "SBI", "560038"):
        assert secret not in caplog.text


def test_hindi_main_is_not_an_address_but_4th_main_is() -> None:
    assert str(mask("Main ghar pe nahi tha", None)) == "Main ghar pe nahi tha"
    assert "4th" not in str(mask("2nd cross, 4th Main, Kamaraj", None))
