"""The address sub-flow's side effects: merging what the customer typed, confirming, and writing.

Called from the graph nodes. Personal data lives in pii_addresses and is looked up by ID here; only the
safe AddressView, reply keys and tokens ("file", "new") travel through graph state. The reply node turns
a token into the address text at the last moment, so the stored message keeps "{address}".
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import regex

from app.agent.address_flow import MAX_BAD_PINCODES, AddressView, assess, city_needed
from app.agent.conversation import Conversation
from app.agent.decide import Action, Booked
from app.agent.ports import PincodeStatus
from app.agent.resolve.address import AddressParts
from app.agent.resolve.resolver import SafeFields
from app.db import conversations as db
from app.messages.templates import fmt_date

Key = tuple[str, dict[str, str]]
NEED_ORDER = ("line1", "house_number", "landmark", "pincode", "city")
_PLAIN_CITY = regex.compile(r"[\p{L}\p{M}]+(?: [\p{L}\p{M}]+){0,2}")
ADDRESS_STAGES = ("confirm_file", "collect", "confirm_new")
# After we ask for the address, "22 Palm Grove" is one: a house number then a name, with no "road" or "street"
# word for the cue-based parser to find. A time ("5 pm"), a duration ("3 days") or a date is not.
_HOUSE_AND_NAME = regex.compile(
    r"(?:(?:flat|house|plot|door|h\.?\s*no\.?|no\.?)\s*)?\d{1,4}[A-Za-z]?(?:[/-]\d{1,4})?"
    r"(?:\s+[\p{L}][\p{L}.'\-]*){1,5}",
    regex.I,
)
_NOT_A_NAME = regex.compile(
    r"(?<![\w])(?:a\.?m\.?|p\.?m\.?|baje|bje|o'?clock|days?|din|hours?|hrs?|minutes?|mins?|weeks?|tarikh|tareekh"
    r"|january|february|march|april|may|june|july|august|september|october|november|december|st|nd|rd|th)(?![\w])",
    regex.I,
)


def _house_and_name(conv: Conversation, parts: AddressParts, f: SafeFields, raw: str) -> AddressParts:
    """The first clause of the reply as the address's first line, when it is a house number and a name."""
    if conv.addr_stage != "collect" or not isinstance(f.date, str) or f.slot != "unknown":
        return parts
    if f.time_hint != "none" or f.confirmation != "unknown" or f.payment != "none" or f.claim_hint != "none":
        return parts
    clause = regex.split(r"[,;\n]", raw.strip(), maxsplit=1)[0].strip()
    if not _HOUSE_AND_NAME.fullmatch(clause) or _NOT_A_NAME.search(clause):
        return parts
    if parts.line1 and not clause.lower().startswith(parts.line1.lower()):
        return parts  # the parser found a different, cue-based line: keep it
    return replace(parts, line1=clause if not parts.line1 or len(clause) > len(parts.line1) else parts.line1)


def merge_typed(rt: Any, conv: Conversation, parts: AddressParts, f: SafeFields, raw: str) -> AddressView:
    """Fold what this message said about the address into the customer's open typed address."""
    parts = _house_and_name(conv, parts, f, raw)
    city = parts.city
    plain = raw.strip()
    if (  # we asked for the city and got a short plain word or two back: that is the city
        conv.awaiting_city and not city and not (parts.line1 or parts.landmark or parts.pincode)
        and f.pincode == "missing" and f.confirmation == "unknown" and f.opt_out == "none"
        and isinstance(f.date, str) and f.slot == "unknown" and _PLAIN_CITY.fullmatch(plain)
    ):  # fmt: skip
        city = plain.title()
    tried_pincode = f.pincode in ("invalid_format", "ambiguous") or parts.pincode is not None
    stored = db.open_typed_address(rt.conn, conv.awb)
    recheck = (  # a pincode we kept because the TMS could not check it: ask the TMS again with this message
        conv.pin_unverified and not tried_pincode and stored is not None and bool(stored.pincode)
    )
    if not (parts.line1 or parts.landmark or city or tried_pincode or recheck):
        return AddressView(False, (), "", False)
    problem = ""
    save: dict[str, str | None] = {
        "line1": parts.line1, "landmark": parts.landmark, "city": city, "pincode": None,
    }  # fmt: skip
    if f.pincode in ("invalid_format", "ambiguous"):
        problem = "invalid"
    elif parts.pincode:
        status = conv.client.check(parts.pincode)  # the TMS says whether we deliver there
        problem = _problem(conv, status)
        if status is not PincodeStatus.NOT_SERVICEABLE:
            save["pincode"] = parts.pincode  # verified, or kept to check again: never asked for twice
    elif recheck:
        assert stored is not None
        problem = _problem(conv, conv.client.check(stored.pincode or ""))
    typed = db.save_typed_address(rt.conn, conv.awb, save, rt.clock())
    mine = {k: getattr(typed, k) for k in ("line1", "landmark", "city", "pincode")}
    file = db.file_address(rt.conn, conv.awb)
    needs = (
        conv.needs | {"city"} if city_needed(typed.pincode, file.pincode if file else None) else conv.needs
    )
    view = assess(mine, needs, details_given=True, pincode_problem=problem)  # type: ignore[arg-type]
    conv.awaiting_city = "city" in view.missing
    return view


def _problem(conv: Conversation, status: PincodeStatus) -> str:
    """The pincode problem for a TMS answer, and whether we are still waiting to be able to check it."""
    conv.pin_unverified = status is PincodeStatus.UNKNOWN
    if status is PincodeStatus.SERVICEABLE:
        return ""
    return "not_served" if status is PincodeStatus.NOT_SERVICEABLE else "unverified"


def address_text(rt: Any, conv: Conversation, which: str) -> str:
    file = db.file_address(rt.conn, conv.awb)
    typed = db.open_typed_address(rt.conn, conv.awb) if which == "new" else None
    return db.format_address(db.effective_address(file, typed))


def current_missing(rt: Any, conv: Conversation) -> list[str]:
    """What is still outstanding for the address typed so far (the pincode-prefix city rule included)."""
    typed = db.open_typed_address(rt.conn, conv.awb)
    file = db.file_address(rt.conn, conv.awb)
    mine = {k: getattr(typed, k, None) for k in ("line1", "landmark", "city", "pincode")}
    needs = (
        conv.needs | {"city"} if city_needed(mine["pincode"], file.pincode if file else None) else conv.needs
    )
    return list(assess(mine, needs, details_given=False, pincode_problem="").missing)  # type: ignore[arg-type]


def _missing(rt: Any, conv: Conversation, view: AddressView, declined: bool) -> str:
    if declined:
        wanted = [n for n in NEED_ORDER if n in conv.needs]
    else:
        wanted = list(view.missing) or current_missing(rt, conv)
    return "|".join(wanted or [n for n in NEED_ORDER if n in conv.needs])


def continue_after_address(rt: Any, conv: Conversation) -> list[Key]:
    """The address is settled. Pick up the booking, keeping any date the customer already gave."""
    if conv.partial_day and conv.partial_slot:
        conv.proposal, conv.stage = Booked(conv.partial_day, conv.partial_slot), "confirming"
        shown = {"date": fmt_date(conv.partial_day), "slot": conv.partial_slot}
        conv.partial_day = conv.partial_slot = None
        db.set_case(rt.conn, conv.case_id, "confirming")
        return [("confirm", shown)]
    if conv.partial_day:
        return [("ask_slot", {})]
    if conv.partial_slot:
        return [("ask_day", {})]
    return [("ask_when", {})]


def _bad_pincode(rt: Any, conv: Conversation, key: str, handoff: Any) -> list[Key]:
    conv.bad_pincodes += 1
    conv.pin_unverified = False
    db.clear_typed_pincode(rt.conn, conv.awb)
    if conv.bad_pincodes >= MAX_BAD_PINCODES:
        handoff(rt, conv, "bad_pincode_limit")
        return [("handoff", {})]
    conv.addr_stage = "collect"
    return [(key, {})]


def run(
    rt: Any, conv: Conversation, a: Action, f: SafeFields, view: AddressView, trace: str, handoff: Any
) -> list[Key]:
    """Perform one address action and return the reply keys. `handoff` is graph.handoff."""
    if (
        conv.proposal is not None
    ):  # an address claim interrupts a confirmation: keep that date, fix the address first
        conv.partial_day, conv.partial_slot = conv.proposal.day, conv.proposal.slot
        conv.proposal = None
        conv.stage = "booked" if conv.booked else "asking"
    if not isinstance(f.date, str):
        conv.partial_day = f.date  # the customer already said when: keep it for after the address
    if f.slot != "unknown":
        conv.partial_slot = f.slot

    match a.kind:
        case "confirm_address":
            conv.addr_stage = "confirm_file"
            return [("confirm_address", {"address": "file"})]
        case "address_as_is":
            file = db.file_address(rt.conn, conv.awb)
            status = conv.client.check(file.pincode if file and file.pincode else "")
            if status is PincodeStatus.UNKNOWN:
                return [("checking", {})]
            if status is PincodeStatus.NOT_SERVICEABLE:  # confirmed as written, but we cannot deliver there
                conv.addr_stage, conv.needs = "collect", conv.needs | {"pincode"}
                return [("pincode_not_served", {}), ("ask_address", {"missing": "pincode"})]
            conv.address_ok, conv.addr_stage = True, "done"
            return [("address_ok", {}), *continue_after_address(rt, conv)]
        case "ask_address":
            declined = a.why.startswith("declined")
            if declined:
                db.discard_typed_address(rt.conn, conv.awb)
                conv.pin_unverified = False
            conv.addr_stage = "collect"
            missing = _missing(rt, conv, view, declined)
            conv.awaiting_city = "city" in missing.split("|")
            return [("ask_address", {"missing": missing})]
        case "bad_pincode" | "pincode_not_served":
            return _bad_pincode(rt, conv, a.kind, handoff)
        case "confirm_new_address":
            conv.addr_stage = "confirm_new"
            return [("confirm_new_address", {"address": "new"})]
        case "address_write" | "address_settle":
            return _write(rt, conv, a, trace, handoff)
    return []


def _write(rt: Any, conv: Conversation, a: Action, trace: str, handoff: Any) -> list[Key]:
    if a.kind == "address_settle":
        outs = conv.addr_writer.recover(conv.case_id)
        out = next((o for o in outs if o.status == "succeeded"), outs[0] if outs else None)
        if out is None:
            conv.addr_stage = "confirm_new"
            return [("ask_address", {"missing": "|".join(n for n in NEED_ORDER if n in conv.needs)})]
    else:
        typed = db.open_typed_address(rt.conn, conv.awb)
        if typed is None:
            conv.addr_stage = "collect"
            return [("ask_address", {"missing": "|".join(n for n in NEED_ORDER if n in conv.needs)})]
        conv.addr_stage = "writing"
        out = conv.addr_writer.update(conv.case_id, conv.ndr_id, conv.awb, typed.id)
    db.audit(rt.conn, conv.case_id, trace, "act", "address_write",
             {"status": out.status, "reason": out.reason}, rt.clock())  # fmt: skip
    if out.status == "succeeded":
        if not out.replayed:
            conv.addr_changes += 1
        conv.address_ok, conv.addr_stage = True, "done"
        return [("address_updated", {}), *continue_after_address(rt, conv)]
    if out.status == "handoff":
        handoff(rt, conv, out.reason)
        return [("handoff_change", {})]
    if out.status == "failed" and out.reason in ("NOT_SERVICEABLE", "BAD_PINCODE"):
        return _bad_pincode(
            rt, conv, "pincode_not_served" if out.reason == "NOT_SERVICEABLE" else "bad_pincode", handoff
        )
    if out.status == "failed" and out.reason == "BAD_ADDRESS":
        conv.addr_stage = "collect"
        return [("ask_address", {"missing": "line1"})]
    if out.status == "failed":
        handoff(rt, conv, f"tms_{out.reason}")
        return [("handoff", {})]
    conv.addr_stage = "writing"  # unknown: settled on the next message, never claimed as done
    return [("checking", {})]


def recheck_in_background(rt: Any, conv: Conversation, handoff: Any) -> list[Key]:
    """The background pass for a pincode kept because the TMS could not check it. Returns the reply keys to
    show the customer now (the address to confirm, what is still missing, or "cannot deliver"); nothing when
    there is nothing to check or the TMS still cannot answer."""
    if (
        not conv.pin_unverified
        or conv.addr_stage != "collect"
        or conv.stage in ("handoff", "opted_out", "writing")
    ):
        return []
    typed = db.open_typed_address(rt.conn, conv.awb)
    if typed is None or not typed.pincode:
        conv.pin_unverified = False
        return []
    status = conv.client.check(typed.pincode)
    if status is PincodeStatus.UNKNOWN:
        return []
    conv.pin_unverified = False
    if status is PincodeStatus.NOT_SERVICEABLE:
        return _bad_pincode(rt, conv, "pincode_not_served", handoff)
    missing = current_missing(rt, conv)
    if missing:
        conv.awaiting_city = "city" in missing
        return [("ask_address", {"missing": "|".join(missing)})]
    conv.addr_stage = "confirm_new"
    return [("confirm_new_address", {"address": "new"})]
