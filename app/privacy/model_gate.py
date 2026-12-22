"""What customer text a model may be given. Fails closed.

The model gets no customer text at all, masked or not, when:
  * the case is an ADDRESS_ISSUE (for the whole case), or
  * an address was detected in the message (house, locality, landmark, pincode, link, coordinates), or
  * the reason code is not one we know to be non-address, or
  * a possible name or place is uncertain (a capitalised word we do not know, or a fuzzy place match).
Masking cannot catch a locality or city typed without a cue word ("Koramangala", "Whitefield"),
and a place name is exactly what must never reach a model. In those cases the model is told the
language, the situation and which fields are missing, and nothing the customer typed.
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum

from app.privacy.masker import Decision
from app.privacy.safe_text import SafeText


class Purpose(StrEnum):
    GENERAL = "general"  # a turn about slot, payment, refusal and so on
    ADDRESS_COLLECTION = "address_collection"  # asking for, or reading, house number/landmark/pincode


# Only these reason codes may carry customer text. ADDRESS_ISSUE, anything new and anything
# unknown is blocked: a code we have not classified is not trusted.
_NON_ADDRESS_REASONS = frozenset(
    {"CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED", "CUSTOMER_REFUSED", "COD_NOT_READY"}
)
_ADDRESS_ENTITY_TYPES = frozenset({"ADDRESS", "LANDMARK", "IN_PINCODE", "COORDINATES", "URL", "PLACE"})


def address_detected(decisions: Iterable[Decision], *, city_found: bool = False) -> bool:
    """True if masking or parsing saw any part of an address (or a pin) in the message."""
    return city_found or any(d.type in _ADDRESS_ENTITY_TYPES for d in decisions)


def customer_text_for_model(
    purpose: Purpose,
    text: SafeText,
    *,
    reason_code: str | None,
    address_detected: bool,
    uncertain: bool = False,
) -> SafeText | None:
    """The customer's words as a model may see them, or None for "send no customer text"."""
    if purpose is not Purpose.GENERAL:
        return None
    if reason_code not in _NON_ADDRESS_REASONS:
        return None
    if address_detected or uncertain:  # uncertain: a possible name or place we cannot place
        return None
    return text
