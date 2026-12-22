"""Which tool handles what the customer is CLAIMING. A plain function: no I/O, no model.

Routing follows the customer's intent first and the NDR reason second. The reason only decides the
tool when the message carries no recognisable claim (for example a bare "ok"). The tool registry
says which tools exist; a claim that maps to a tool that is not built yet goes to the desk with the
tool's name as the reason, so every gap shows up in the audit trail instead of being guessed at.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from app.agent.resolve.resolver import SafeFields


class Tool(StrEnum):
    OPT_OUT = "opt_out"
    RESCHEDULE = "reschedule"
    ADDRESS_UPDATE = "address_update"
    PAYMENT_MODE = "payment_mode"
    RTO = "rto"
    DESK = "desk"


BUILT = frozenset({Tool.OPT_OUT, Tool.RESCHEDULE, Tool.ADDRESS_UPDATE, Tool.RTO, Tool.PAYMENT_MODE})

# What a failed delivery usually needs, used only when the customer's message says nothing specific.
REASON_DEFAULT: dict[str, Tool] = {
    "CUSTOMER_NOT_REACHABLE": Tool.RESCHEDULE,
    "FUTURE_DELIVERY_REQUESTED": Tool.RESCHEDULE,
    "ADDRESS_ISSUE": Tool.ADDRESS_UPDATE,
    "COD_NOT_READY": Tool.PAYMENT_MODE,
    "CUSTOMER_REFUSED": Tool.RTO,
}

DATE_PROBLEMS = frozenset(
    {"out_of_window", "sunday", "past", "multiple_dates", "weekday_is_today", "ambiguous_kal"}
)


@dataclass(frozen=True)
class Route:
    tool: Tool
    claim: str  # what the customer said: opt_out, address, reschedule, or none
    why: str  # "claim" when the message decided it, "reason_default" when the NDR reason did


def address_claim(f: SafeFields) -> bool:
    """A landmark or city is address talk on its own. A pincode or house number could also be part of
    a date ("23/12", "2 din baad"), so those only count when the message names no day or slot."""
    strong = f.has_landmark or f.has_city
    weak = f.pincode != "missing" or f.has_house_number
    says_when = not isinstance(f.date, str) or f.slot != "unknown" or f.time_hint != "none"
    return strong or (weak and not says_when)


def _says_when(f: SafeFields, date_reason: str) -> bool:
    return (
        not isinstance(f.date, str)
        or f.slot != "unknown"
        or f.time_hint != "none"
        or date_reason in DATE_PROBLEMS
    )


def _reschedule_claim(f: SafeFields, stage: str, date_reason: str) -> bool:
    says_when = _says_when(f, date_reason)
    answering_a_proposal = stage == "confirming" and f.confirmation != "unknown"
    return says_when or answering_a_proposal


def route(
    f: SafeFields,
    *,
    reason_code: str,
    stage: str,
    date_reason: str,
    partial: bool = False,
    claim: str | None = None,
) -> Route:
    """Priority when a message makes several claims: STOP, then address, then reschedule.
    Address outranks a date because a new slot on a wrong address fails again."""
    if f.opt_out == "opt_out":
        return Route(Tool.OPT_OUT, "opt_out", "claim")
    if address_claim(f):
        return Route(Tool.ADDRESS_UPDATE, "address", "claim")
    if f.payment != "none" and not _says_when(f, date_reason):
        return Route(Tool.PAYMENT_MODE, "payment", "claim")  # "no cash" with a new day is still a booking
    if _reschedule_claim(f, stage, date_reason):
        return Route(Tool.RESCHEDULE, "reschedule", "claim")
    if claim in ("refusal", "never_ordered"):  # a classifier's claim, used only when the rules found none
        return Route(Tool.RTO, claim, "classifier")
    if claim == "payment":
        return Route(Tool.PAYMENT_MODE, claim, "classifier")
    if stage in ("confirming", "booked") or partial:
        return Route(Tool.RESCHEDULE, "none", "in_progress")  # mid-conversation: stay with the tool
    return Route(REASON_DEFAULT.get(reason_code, Tool.DESK), "none", "reason_default")
