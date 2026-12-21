"""The address sub-flow, as plain functions: what is still needed, and is the address ready to confirm.

Nothing here touches the database, the TMS or a model. The graph node fetches the parts, calls these,
and passes only the safe result (AddressView) to decide(). The courier remark is read here, in code, to
decide what to ask for; it is never sent to a model.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from app.privacy.cues import has_house_number

Need = Literal["line1", "house_number", "landmark", "pincode", "city"]
PincodeProblem = Literal["", "invalid", "not_served", "unverified"]

# What the courier wrote tells us what is missing. Anything else asks for the full address.
_REMARK_NEEDS: dict[str, frozenset[Need]] = {
    "pincode mismatch": frozenset({"pincode"}),
    "address incomplete, house number missing": frozenset({"house_number"}),
    "could not locate, landmark needed": frozenset({"landmark"}),
}
DEFAULT_NEEDS: frozenset[Need] = frozenset({"line1", "pincode"})
MAX_BAD_PINCODES = 2  # proposed by the team, not yet confirmed: the second bad pincode goes to the desk


def city_needed(typed_pincode: str | None, file_pincode: str | None) -> bool:
    """A new pincode whose first three digits differ from the one on file is probably another city, so
    the city on file cannot be trusted and the customer is asked for it."""
    return bool(typed_pincode and file_pincode and typed_pincode[:3] != file_pincode[:3])


def needs_from_remark(remark: str) -> frozenset[Need]:
    return _REMARK_NEEDS.get(remark.strip().lower(), DEFAULT_NEEDS)


@dataclass(frozen=True)
class AddressView:
    """Safe facts about the address being collected. No values, so it may sit in graph state."""

    details_given: bool  # this message carried at least one address part
    missing: tuple[Need, ...]
    pincode_problem: PincodeProblem
    ready: bool  # nothing missing and any typed pincode is serviceable


def assess(
    typed: Mapping[str, str | None],
    needs: frozenset[Need],
    *,
    details_given: bool,
    pincode_problem: PincodeProblem,
) -> AddressView:
    """`typed` is everything the customer has typed so far (line1, landmark, city, pincode)."""
    missing: list[Need] = []
    line1 = typed.get("line1")
    if "line1" in needs and not line1:
        missing.append("line1")
    if "house_number" in needs and not (line1 and has_house_number(line1)):
        missing.append("house_number")
    if "landmark" in needs and not typed.get("landmark"):
        missing.append("landmark")
    if "pincode" in needs and not typed.get("pincode"):
        missing.append("pincode")
    if "city" in needs and not typed.get("city"):
        missing.append("city")
    ready = not missing and pincode_problem == ""
    return AddressView(details_given, tuple(missing), pincode_problem, ready)
