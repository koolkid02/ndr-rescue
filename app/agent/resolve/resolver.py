"""One call that resolves everything from the customer's raw text, locally, with no model.

`Resolution.safe` is what may enter graph state. `Resolution.address` is PII: code persists it
behind an address id and never returns it into state or logs (its repr hides the values).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal

from app.agent.ports import PincodeChecker, PincodeStatus
from app.agent.resolve.address import AddressParts, extract_address
from app.agent.resolve.dates import resolve_date
from app.agent.resolve.intent import detect_confirmation, detect_opt_out
from app.agent.resolve.slots import resolve_slot
from app.agent.resolve.types import Confirmation, OptOut, Slot, Unknown

PincodeState = Literal[
    "missing", "ambiguous", "invalid_format", "valid_format", "serviceable", "not_serviceable", "unknown"
]


@dataclass(frozen=True)
class ResolveDecision:
    """Which rule decided which field, and how. Never a value, so it is safe to log."""

    field: str
    rule_id: str
    outcome: str  # "ok", or the reason the answer is unknown


@dataclass(frozen=True)
class SafeFields:
    date: date | Unknown
    slot: Slot | Unknown
    opt_out: OptOut
    confirmation: Confirmation
    pincode: PincodeState
    has_house_number: bool
    has_landmark: bool
    has_city: bool


@dataclass(frozen=True)
class Resolution:
    safe: SafeFields
    address: AddressParts  # PII
    decisions: tuple[ResolveDecision, ...]


def resolve(text: str, today: date, pincodes: PincodeChecker | None = None) -> Resolution:
    d = resolve_date(text, today)
    s = resolve_slot(text)
    opt, opt_rule = detect_opt_out(text)
    conf, conf_rule = detect_confirmation(text)
    addr = extract_address(text)

    pin: PincodeState
    if addr.pincode_format in ("none", "invalid_format", "ambiguous"):
        pin = "missing" if addr.pincode_format == "none" else addr.pincode_format
    elif pincodes is None:
        pin = "valid_format"
    else:
        try:
            status = pincodes.check(addr.parts.pincode or "")
        except Exception:
            status = PincodeStatus.UNKNOWN  # an unreachable TMS is "unknown", not a no
        pin = status.value

    decisions = [
        ResolveDecision("date", d.rule_id, d.reason),
        ResolveDecision("slot", s.rule_id, s.reason),
        ResolveDecision("opt_out", opt_rule, opt),
        ResolveDecision("confirmation", conf_rule, conf),
        ResolveDecision("pincode", "ADDR-PIN-STATUS-01", pin),
        *(ResolveDecision("address", r, "ok") for r in addr.rule_ids),
    ]
    return Resolution(
        SafeFields(
            date=d.value,
            slot=s.value,
            opt_out=opt,
            confirmation=conf,
            pincode=pin,
            has_house_number=addr.has_house_number,
            has_landmark=addr.parts.landmark is not None,
            has_city=addr.parts.city is not None,
        ),
        addr.parts,
        tuple(decisions),
    )
