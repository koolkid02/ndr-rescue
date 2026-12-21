"""The model gets no customer text in an ADDRESS_ISSUE case, or when an address is detected.

Masking cannot catch a locality or city typed without a cue word, so these cases drop the
customer's words entirely instead of trusting detection (hard rule 1).
"""

from __future__ import annotations

import pytest

from app.privacy.masker import mask, mask_turn
from app.privacy.model_gate import Purpose, address_detected, customer_text_for_model
from app.privacy.safe_text import SafeText

# Places with no cue word. The masker lets every one of these through (see test_known_failures).
UNCUED = [
    "Deliver at Koramangala",
    "Whitefield mein hai ghar",
    "Bandra West, Mumbai",
    "Banjara Hills Hyderabad",
    "Adyar, Chennai",
    "Bengaluru",
    "Ranchi",
    "मैं दिल्ली में हूँ",
    "कोरमंगला में रहता हूँ",
    "சென்னையில் இருக்கிறேன்",
    "அடையாறு",
]
OTHER_REASONS = ["CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED", "CUSTOMER_REFUSED", "COD_NOT_READY"]


def _ask(
    text: str, reason: str | None, *, purpose: Purpose = Purpose.GENERAL, city: bool = False
) -> SafeText | None:
    result = mask_turn([text], None)
    return customer_text_for_model(
        purpose,
        result.messages[0].text,
        reason_code=reason,
        address_detected=address_detected(result.decisions, city_found=city),
    )


@pytest.mark.parametrize("text", UNCUED + ["Haan sahi hai", "kal shaam ko aana"])
def test_an_address_issue_case_never_sends_customer_text(text: str) -> None:
    assert _ask(text, "ADDRESS_ISSUE") is None  # even when nothing was detected


@pytest.mark.parametrize("reason", OTHER_REASONS)
@pytest.mark.parametrize(
    "text",
    [
        "Flat 302, Koramangala",  # house cue
        "near SBI ATM",  # landmark
        "my pin is 560038",  # pincode
        "https://maps.app.goo.gl/abc123",  # a shared pin
        "12.971598, 77.594566",  # coordinates
        "Gandhi Nagar",  # locality suffix
    ],
)
def test_any_message_with_an_address_sends_no_customer_text(text: str, reason: str) -> None:
    assert _ask(text, reason) is None


@pytest.mark.parametrize("reason", OTHER_REASONS)
def test_a_known_city_found_by_the_parser_blocks_the_text(reason: str) -> None:
    assert _ask("send it to Mumbai", reason, city=True) is None


@pytest.mark.parametrize("reason", OTHER_REASONS)
def test_an_ordinary_turn_still_gets_the_masked_text(reason: str) -> None:
    result = mask_turn(["Haan sahi hai, kal shaam ko aana"], None)
    out = customer_text_for_model(
        Purpose.GENERAL, result.messages[0].text, reason_code=reason, address_detected=False
    )
    assert out is result.messages[0].text


@pytest.mark.parametrize("reason", ["something_new", "", None, "address_issue"])
def test_an_unknown_reason_code_fails_closed(reason: str | None) -> None:
    assert _ask("Haan sahi hai", reason) is None


def test_address_collection_purpose_never_passes_text() -> None:
    assert _ask("Haan sahi hai", "CUSTOMER_NOT_REACHABLE", purpose=Purpose.ADDRESS_COLLECTION) is None
    assert _ask("ok", "CUSTOMER_NOT_REACHABLE", purpose="other") is None  # type: ignore[arg-type]


def test_every_purpose_is_decided_on_purpose() -> None:
    # adding a Purpose member must be a conscious choice: only GENERAL may pass text today
    safe = mask("ok", None)
    passing = {
        p
        for p in Purpose
        if isinstance(
            customer_text_for_model(p, safe, reason_code="CUSTOMER_REFUSED", address_detected=False), SafeText
        )
    }
    assert passing == {Purpose.GENERAL}


def test_uncued_places_in_a_non_address_case_are_the_known_gap() -> None:
    # Documented, not hidden: in a non-address case an uncued place name is not detected, so it
    # would pass. test_known_failures counts these; the ADDRESS_ISSUE rule above is the backstop.
    assert _ask("Deliver at Koramangala", "COD_NOT_READY") is not None
