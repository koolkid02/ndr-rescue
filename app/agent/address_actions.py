"""The address sub-flow's side effects: merging what the customer typed, confirming, and writing.

Called from the graph nodes. Personal data lives in pii_addresses and is looked up by ID here; only the
safe AddressView, reply keys and tokens ("file", "new") travel through graph state. The reply node turns
a token into the address text at the last moment, so the stored message keeps "{address}".
"""

from __future__ import annotations

from typing import Any

from app.agent.address_flow import MAX_BAD_PINCODES, AddressView, assess
from app.agent.conversation import Conversation
from app.agent.decide import Action, Booked
from app.agent.ports import PincodeStatus
from app.agent.resolve.address import AddressParts
from app.agent.resolve.resolver import SafeFields
from app.db import conversations as db
from app.messages.templates import fmt_date

Key = tuple[str, dict[str, str]]
NEED_ORDER = ("line1", "house_number", "landmark", "pincode")
ADDRESS_STAGES = ("confirm_file", "collect", "confirm_new")


def merge_typed(rt: Any, conv: Conversation, parts: AddressParts, f: SafeFields) -> AddressView:
    """Fold what this message said about the address into the customer's open typed address."""
    tried_pincode = f.pincode in ("invalid_format", "ambiguous") or parts.pincode is not None
    if not (parts.line1 or parts.landmark or parts.city or tried_pincode):
        return AddressView(False, (), "", False)
    problem = ""
    save: dict[str, str | None] = {
        "line1": parts.line1, "landmark": parts.landmark, "city": parts.city, "pincode": None,
    }  # fmt: skip
    if f.pincode in ("invalid_format", "ambiguous"):
        problem = "invalid"
    elif parts.pincode:
        status = conv.client.check(parts.pincode)  # the TMS says whether we deliver there
        if status is PincodeStatus.SERVICEABLE:
            save["pincode"] = parts.pincode
        else:
            problem = "not_served" if status is PincodeStatus.NOT_SERVICEABLE else "unverified"
    typed = db.save_typed_address(rt.conn, conv.awb, save, rt.clock())
    mine = {k: getattr(typed, k) for k in ("line1", "landmark", "city", "pincode")}
    return assess(mine, conv.needs, details_given=True, pincode_problem=problem)  # type: ignore[arg-type]


def address_text(rt: Any, conv: Conversation, which: str) -> str:
    file = db.file_address(rt.conn, conv.awb)
    typed = db.open_typed_address(rt.conn, conv.awb) if which == "new" else None
    return db.format_address(db.effective_address(file, typed))


def _missing(conv: Conversation, view: AddressView, declined: bool) -> str:
    wanted = [n for n in NEED_ORDER if n in conv.needs] if declined else list(view.missing)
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
            conv.addr_stage = "collect"
            return [("ask_address", {"missing": _missing(conv, view, declined)})]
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
        outs = conv.addr_writer.recover()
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
