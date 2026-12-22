"""Cities, localities, hand-over names and OTPs are masked locally, with fuzzy matching for typos."""

from __future__ import annotations

import pytest

from app.privacy.masker import mask_turn
from app.privacy.places import find_place_spans, has_possible_name


def masked(text: str) -> str:
    return str(mask_turn([text], None).messages[0].text)


def types(text: str) -> set[str]:
    return {d.type for d in mask_turn([text], None).decisions}


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("Deliver at Koramangala", "Koramangala"),
        ("Whitefield mein hai ghar", "Whitefield"),
        ("Bandra West, Mumbai", "Bandra"),
        ("Banjara Hills Hyderabad", "Banjara"),
        ("Adyar, Chennai", "Adyar"),
        ("Bengaluru", "Bengaluru"),
        ("I live in Mumbai", "Mumbai"),
        ("Ranchi", "Ranchi"),
        ("मैं दिल्ली में हूँ", "दिल्ली"),
        ("Navi Mumbai side", "Navi"),
        ("I am in Coimbatore", "Coimbatore"),
        ("send it to Lucknow", "Lucknow"),
        ("HSR Layout, Bangalore", "Bangalore"),
        ("Gachibowli", "Gachibowli"),
    ],
)
def test_a_listed_place_is_masked_as_place(text: str, secret: str) -> None:
    out = masked(text)
    assert secret not in out and ("{place}" in out or "{address}" in out)


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("Bengluru", "Bengluru"),  # a letter missing
        ("Dehli", "Dehli"),  # two letters swapped
        ("Hydrabad", "Hydrabad"),
        ("Koramangla", "Koramangla"),
        ("Whitefeild", "Whitefeild"),
        ("Coimbatur", "Coimbatur"),
        ("Ahmedabd", "Ahmedabd"),
    ],
)
def test_a_typo_of_a_place_of_five_letters_or_more_is_masked_as_uncertain(text: str, secret: str) -> None:
    out = masked(text)
    assert secret not in out
    assert {s.rule_id for s in find_place_spans(text)} == {"PLACE-FUZZY-01"}
    assert "PLACE" in types(text)  # an address-type decision, so the model is not called


def test_a_short_word_is_never_fuzzy_matched() -> None:
    assert find_place_spans("Pume Agre Surt") == []  # four letters or fewer near a place: left alone


@pytest.mark.parametrize(
    "text",
    [
        "tomorrow evening please", "thank you, sales team", "I will pay later", "the parcel has a panel",
        "send it today", "Haan sahi hai, kal shaam ko aana", "what is the price", "the gate is open",
        "the baker and the banker", "Monday morning works", "kal dopahar theek hai", "I can pay online",
    ],
)  # fmt: skip
def test_ordinary_words_are_not_taken_for_places(text: str) -> None:
    assert find_place_spans(text) == [] and masked(text) == text


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("Rahul ko de dena", "Rahul"),
        ("give it to Rahul", "Rahul"),
        ("Give this parcel to Mr Sharma", "Sharma"),
        ("hand it over to priya", "priya"),
        ("deliver it to Suresh Kumar please", "Suresh"),
        ("Rahul will collect it", "Rahul"),
        ("rahul ko dedo", "rahul"),
        ("राहुल को दे देना", "राहुल"),
        ("ராகுலிடம் கொடுங்கள்", "ராகுல"),
    ],
)
def test_a_person_named_to_receive_the_parcel_is_masked_as_name(text: str, secret: str) -> None:
    out = masked(text)
    assert secret not in out and "{name}" in out


@pytest.mark.parametrize(
    "text",
    [
        "give it to the guard",
        "give it to me",
        "mujhe de dena",
        "leave it with security",
        "send it to my neighbour",
    ],
)
def test_a_hand_over_to_a_role_or_pronoun_is_not_a_name(text: str) -> None:
    assert "{name}" not in masked(text)


def test_an_otp_is_an_otp_and_not_a_pincode() -> None:
    for text in ("my otp is 482913", "482913 is the OTP", "OTP: 4829", "the code OTP 48291037"):
        out = masked(text)
        assert "{otp}" in out and "{pincode}" not in out and not any(c.isdigit() for c in out), text
        assert "IN_PINCODE" not in types(text) and "OTP" in types(text)
    assert masked("pincode 560034") == "pincode {pincode}"  # a real pincode is still a pincode


@pytest.mark.parametrize("text", ["Call Suresh at the gate", "ask Meena about it", "so Rohan said so"])
def test_a_capitalised_unknown_word_is_an_uncertain_name(text: str) -> None:
    assert has_possible_name(masked(text))


@pytest.mark.parametrize(
    "text",
    ["Tomorrow evening please", "STOP", "I will pay by UPI", "Haan, Monday ok", "Hello. Yes, COD is fine"],
)
def test_ordinary_capitals_are_not_uncertain(text: str) -> None:
    assert not has_possible_name(masked(text))
