"""The address rules as plain functions: what the courier remark asks for, and what is still missing."""

from __future__ import annotations

from app.agent.address_flow import DEFAULT_NEEDS, assess, needs_from_remark


def test_the_courier_remark_decides_what_to_ask_for() -> None:
    assert needs_from_remark("Pincode mismatch") == {"pincode"}
    assert needs_from_remark("Address incomplete, house number missing") == {"house_number"}
    assert needs_from_remark("Could not locate, landmark needed") == {"landmark"}
    assert needs_from_remark("  POINCODE MISMATCH ") == DEFAULT_NEEDS  # unknown wording: ask for the lot
    assert needs_from_remark("something new") == DEFAULT_NEEDS


def test_missing_parts_add_up_and_a_house_number_is_a_real_number() -> None:
    needs = frozenset({"house_number", "pincode"})
    v = assess({"line1": "Gandhi Nagar", "pincode": None}, needs, details_given=True, pincode_problem="")
    assert v.missing == ("house_number", "pincode") and not v.ready
    v = assess(
        {"line1": "Flat 12, Gandhi Nagar", "pincode": "560038"}, needs, details_given=True, pincode_problem=""
    )
    assert v.missing == () and v.ready


def test_a_pincode_problem_is_never_ready() -> None:
    v = assess(
        {"line1": "Flat 12", "pincode": None},
        frozenset({"line1"}),
        details_given=True,
        pincode_problem="not_served",
    )
    assert not v.ready


def test_the_view_holds_no_address_values() -> None:
    v = assess(
        {"line1": "Flat 12, Gandhi Nagar", "pincode": "560038"},
        DEFAULT_NEEDS,
        details_given=True,
        pincode_problem="",
    )
    assert "Gandhi" not in repr(v) and "560038" not in repr(v)
