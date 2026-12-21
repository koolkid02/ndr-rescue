"""The resolver as the graph node will use it: safe fields out, PII kept apart."""

from __future__ import annotations

import dataclasses
from datetime import date

from app.agent.ports import PincodeStatus
from app.agent.resolve.resolver import SafeFields, resolve
from tests.fakes import FakePincodeChecker

MON = date(2026, 12, 21)
TEXT = "Flat 302, Shanti Apartments, near SBI ATM, Mumbai, pincode 560038. Kal shaam ko bhej do"


def test_one_message_resolves_everything() -> None:
    r = resolve(TEXT, MON, FakePincodeChecker({"560038"}))
    assert r.safe == SafeFields(
        date=date(2026, 12, 22),
        slot="evening",
        opt_out="none",
        confirmation="unknown",
        pincode="serviceable",
        has_house_number=True,
        has_landmark=True,
        has_city=True,
    )
    assert r.address.pincode == "560038" and r.address.city == "Mumbai"


def test_pincode_states() -> None:
    cases = [
        (FakePincodeChecker({"560038"}), "pincode 560038", "serviceable"),
        (FakePincodeChecker({"560038"}), "pincode 400021", "not_serviceable"),
        (FakePincodeChecker(set(), down=True), "pincode 560038", "unknown"),  # TMS can't answer
        (FakePincodeChecker(set(), explode=True), "pincode 560038", "unknown"),  # never a crash, never a "no"
        (None, "pincode 560038", "valid_format"),
        (FakePincodeChecker({"560038"}), "pincode 41102", "invalid_format"),
        (FakePincodeChecker({"560038"}), "pincode 560038 or 560037", "ambiguous"),
        (FakePincodeChecker({"560038"}), "Flat 5, Gandhi Nagar", "missing"),
    ]
    for checker, text, expected in cases:
        assert resolve(text, MON, checker).safe.pincode == expected, text


def test_checker_is_not_called_without_a_valid_pincode() -> None:
    checker = FakePincodeChecker({"560038"})
    resolve("pincode 41102", MON, checker)
    resolve("no pincode here", MON, checker)
    assert checker.calls == []


def test_opt_out_beats_everything_else_in_the_same_message() -> None:
    r = resolve("stop bhejna band karo, kal shaam ko aana", MON)
    assert r.safe.opt_out == "opt_out"


def test_safe_fields_hold_only_allowed_kinds_of_value() -> None:
    allowed = {
        "date",
        "slot",
        "opt_out",
        "confirmation",
        "pincode",
        "has_house_number",
        "has_landmark",
        "has_city",
    }
    assert {f.name for f in dataclasses.fields(SafeFields)} == allowed
    r = resolve(TEXT, MON, FakePincodeChecker({"560038"}))
    for f in dataclasses.fields(r.safe):
        assert isinstance(getattr(r.safe, f.name), (str, bool, date))
    # the free-text parts of the address never appear in the safe fields
    assert not any(v in repr(r.safe) for v in ("302", "Shanti", "SBI", "Mumbai", "560038"))


def test_decisions_explain_without_values() -> None:
    r = resolve(TEXT, MON, FakePincodeChecker({"560038"}))
    shown = repr(r.decisions)
    assert "DATE-REL-01" in shown and "SLOT-WORD-01" in shown
    for secret in ("302", "Shanti", "SBI", "Mumbai", "560038"):
        assert secret not in shown
    assert secret not in repr(r)  # even the whole Resolution hides the address values


def test_unknown_everywhere_for_small_talk() -> None:
    s = resolve("hello, who is this?", MON).safe
    assert (s.date, s.slot, s.opt_out, s.confirmation, s.pincode) == (
        "unknown",
        "unknown",
        "none",
        "unknown",
        "missing",
    )


def test_pincode_status_enum_values_match_the_resolver_states() -> None:
    assert {s.value for s in PincodeStatus} <= {"serviceable", "not_serviceable", "unknown"}
