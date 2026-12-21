"""Typed-address parsing: line1, landmark, city, pincode, house number. Local, no model."""

from __future__ import annotations

import pytest

from app.agent.resolve.address import extract_address
from tests.fixtures.address_cases import MESSY, STANDARD, AddrCase


def _norm(s: str | None) -> str | None:
    return None if s is None else " ".join(s.replace(",", " ").split()).casefold()


def _check(case: AddrCase) -> None:
    r = extract_address(case.text)
    p = r.parts
    assert _norm(p.line1) == _norm(case.line1), f"line1: {p.line1!r}"
    assert _norm(p.landmark) == _norm(case.landmark), f"landmark: {p.landmark!r}"
    assert p.city == case.city, f"city: {p.city!r}"
    assert p.pincode == case.pincode, f"pincode: {p.pincode!r}"
    assert r.pincode_format == case.fmt
    assert r.has_house_number is case.house


@pytest.mark.parametrize("case", STANDARD, ids=lambda c: c.id)
def test_standard_addresses(case: AddrCase) -> None:
    _check(case)


@pytest.mark.parametrize("case", MESSY, ids=lambda c: c.id)
def test_messy_addresses(case: AddrCase) -> None:
    _check(case)


def test_a_bare_house_number_reply_counts_as_a_house_number() -> None:
    assert extract_address("108").has_house_number is True
    assert extract_address("14A").has_house_number is True


def test_sector_alone_is_not_a_house_number() -> None:
    assert extract_address("Sector 21, Gandhi Nagar").has_house_number is False


def test_repr_hides_every_value() -> None:
    r = extract_address("Flat 302, Shanti Apartments, near SBI ATM, Mumbai 400013")
    shown = repr(r)
    for secret in ("302", "Shanti", "SBI", "Mumbai", "400013"):
        assert secret not in shown


def test_rule_ids_explain_without_values() -> None:
    r = extract_address("Flat 302, near SBI ATM, pincode 560038")
    assert "ADDR-PIN-OK-01" in r.rule_ids and "LM-PREFIX-01" in r.rule_ids
    assert not any(ch.isdigit() and ch in "302560038" and len(rid) > 20 for rid in r.rule_ids for ch in rid)
