"""What to do with one customer message. A plain function: no I/O, no model, easy to test.

Inputs are safe fields only (resolved dates, slots, intents) plus what the conversation already
agreed. The graph's act node performs whatever this returns; nothing here touches the TMS.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal

from app.agent.address_flow import MAX_BAD_PINCODES, AddressView
from app.agent.resolve.resolver import SafeFields
from app.agent.routing import BUILT, Tool, address_claim, route

Kind = Literal[
    "opt_out", "handoff", "handoff_change", "propose", "write", "ask_when", "ask_day", "ask_slot",
    "invalid_date", "clarify", "ack_booked", "checking", "pincode_pending", "no_reply",
    "confirm_address", "address_as_is", "ask_address", "bad_pincode", "pincode_not_served",
    "confirm_new_address", "address_write", "address_settle",
    "offer_options", "propose_rto", "rto_write", "soft_stop",
    "offer_prepaid", "propose_prepaid", "pay_write",
    "slot_passed", "none_today", "night_time", "ask_ampm",
]  # fmt: skip

MAX_UNCLEAR = 2
BAD_DATE_REASONS = frozenset({"out_of_window", "sunday", "past"})


@dataclass(frozen=True)
class Booked:
    day: date
    slot: str


@dataclass(frozen=True)
class Context:
    reason_code: str
    stage: Literal["asking", "confirming", "writing", "booked", "handoff", "opted_out", "rto_done"]
    today: date
    proposal: Booked | None = None
    partial_day: date | None = None
    partial_slot: str | None = None
    booked: Booked | None = None
    changes_used: int = 0
    unclear: int = 0
    addr_stage: str = "none"
    address_ok: bool = True
    bad_pincodes: int = 0
    addr_changes: int = 0
    rto_stage: str = "none"
    pay_stage: str = "none"  # none, offer (asked online or another slot), confirm, writing
    prepaid_done: bool = False
    last_key: str | None = None  # the question we sent last, and whether it was already the reworded one
    reworded: bool = False
    slots_left: tuple[str, ...] = ("morning", "afternoon", "evening")  # still bookable today (IST cutoffs)


@dataclass(frozen=True)
class Action:
    kind: Kind
    day: date | None = None
    slot: str | None = None
    why: str = ""  # a rule or reason name, never customer words


def decide(
    ctx: Context,
    f: SafeFields,
    date_reason: str,
    *,
    blocked: bool = False,
    view: AddressView | None = None,
    claim: str | None = None,
) -> Action:
    """One customer message in, one action out. STOP is checked first, in every stage and for every
    NDR reason, before anything else can intercept the message."""
    if ctx.stage == "opted_out":
        return Action("no_reply", why="opted_out")  # already stopped and acknowledged: silence from here
    if f.opt_out == "opt_out":
        return Action("opt_out", why="stop")  # whatever else the message says, whatever state we are in
    if blocked:
        return Action("handoff", why="guard_blocked")  # nothing about the text is trusted
    if claim == "opt_out":  # the model was sure (code checked its confidence): a real STOP
        return Action("opt_out", why="llm_stop")
    if f.opt_out == "unknown":
        return Action("handoff", why="ambiguous_stop")  # a person decides, we never guess
    if ctx.stage == "handoff":
        return Action("no_reply", why="with_desk")
    if ctx.stage == "writing":
        return Action("checking", why="write_unsettled")  # never say "done" until the TMS shows it
    if f.wants_person:
        return Action("handoff", why="asked_for_person")  # a clear request for a person: one takes over

    view = view or AddressView(False, (), "", False)
    if claim == "abuse":
        return Action(
            "handoff", why="abuse"
        )  # end politely, a person follows up, no TMS write: in every flow
    # "cancel", "return it", "never ordered": not a yes/no to whatever we last asked, unless it also says so
    rto_claim = (
        claim in ("refusal", "never_ordered") and f.confirmation == "unknown" and not view.details_given
    )
    if (
        claim == "address_wrong"
        and not view.details_given
        and ctx.stage != "rto_done"
        and ctx.addr_stage in ("none", "done", "confirm_file", "confirm_new")
    ):  # "my address is wrong", for any NDR reason: the address flow, before anything is booked
        if ctx.addr_changes >= 1:
            return Action("handoff_change", why="address_change_limit")
        return Action("ask_address", why="declined_wrong_address")
    if ctx.stage == "rto_done":
        return Action("handoff", why="after_rto")  # the return is booked: nothing further is automatic
    if ctx.rto_stage == "writing":
        return Action("rto_write", why="resume")
    if ctx.rto_stage == "confirm":  # we asked "shall I arrange the return?"
        says_when = not isinstance(f.date, str) or f.slot != "unknown"
        if not says_when and f.confirmation == "yes":
            return Action("rto_write", why="confirmed")
        if not says_when and f.confirmation == "no":
            return Action("offer_options", why="declined_rto")
        if not says_when:
            return _unclear(ctx, "propose_rto")
        # they named a new day instead: carry on as a reschedule below
    if ctx.pay_stage == "writing":
        return Action("pay_write", why="resume")
    if ctx.pay_stage in ("offer", "confirm") and ctx.addr_stage not in (
        "collect",
        "confirm_file",
        "confirm_new",
    ):
        if claim == "opt_out_unsure":
            return Action("soft_stop", why="llm_suspects_opt_out")
        if claim == "abuse":
            return Action("handoff", why="abuse")
        skip = view.details_given or address_claim(f) or rto_claim
        pay = None if skip else _prepaid_step(ctx, f, date_reason, claim)
        if pay is not None:
            return pay  # otherwise they named a new day instead: carry on as a reschedule below
    if ctx.addr_stage == "writing":
        return Action("address_settle", why="write_unsettled")
    if (
        ctx.addr_stage == "confirm_file" and not rto_claim
    ):  # we showed the address on file and asked if it is right
        if view.details_given:
            return _address_progress(ctx, view)  # they corrected it instead of confirming
        if f.confirmation == "yes":
            return Action("address_as_is", why="confirmed")
        if f.confirmation == "no":
            return Action("ask_address", why="declined_file_address")
        return _unclear(ctx, "confirm_address")
    if ctx.addr_stage == "collect" and not rto_claim:
        return _address_progress(ctx, view) if view.details_given else _unclear(ctx, "ask_address")
    if ctx.addr_stage == "confirm_new" and not rto_claim:  # we showed what we are about to write and asked
        if view.details_given:
            return _address_progress(ctx, view)
        if f.confirmation == "yes":
            return Action("address_write", why="confirmed")
        if f.confirmation == "no":
            return Action("ask_address", why="declined_new_address")
        return _unclear(ctx, "confirm_new_address")

    if (
        claim == "opt_out_unsure"
    ):  # the model named opt_out without enough confidence: pause and flag the desk, no TMS write
        return Action("soft_stop", why="llm_suspects_opt_out")
    if claim == "abuse":
        return Action("handoff", why="abuse")  # end politely, a person follows up, no TMS write
    partial = ctx.partial_day is not None or ctx.partial_slot is not None
    r = route(
        f, reason_code=ctx.reason_code, stage=ctx.stage, date_reason=date_reason, partial=partial, claim=claim
    )
    tool = r.tool
    if tool is Tool.ADDRESS_UPDATE:
        if view.details_given:
            if ctx.addr_changes >= 1:
                return Action("handoff_change", why="address_change_limit")
            return _address_progress(ctx, view)  # address first; any date they gave is kept
        if not ctx.address_ok:
            return Action("confirm_address", why="reason_default")
        tool = Tool.RESCHEDULE  # the address is settled: carry on with the booking
    if tool is Tool.RESCHEDULE and ctx.reason_code == "ADDRESS_ISSUE" and not ctx.address_ok:
        return Action("confirm_address", why="address_first")  # confirm the address before booking
    if tool is Tool.PAYMENT_MODE and ctx.prepaid_done:
        tool = Tool.RESCHEDULE  # already prepaid: all that is left is the day
    elif tool is Tool.PAYMENT_MODE:
        if f.payment == "prepaid":
            return Action("propose_prepaid", why="claimed")
        return Action("offer_prepaid", why="no_cash" if f.payment == "no_cash" else "reason_default")
    if tool is Tool.RTO:
        if ctx.booked is not None:
            return Action("handoff", why="rto_after_booking")  # a slot is booked: the desk untangles it
        if claim in ("refusal", "never_ordered"):
            return Action("propose_rto", why=claim)
        return _unclear(ctx, "offer_options")  # a refused case with no claim yet: ask why, offer the options
    if claim in ("off_topic", "complaint"):
        return _unclear(ctx, "clarify")  # steer back to the question (a complaint is apologised for first)
    if tool not in BUILT:
        return Action("handoff", why=f"tool_not_built:{tool}")  # named, so the gap is countable
    if tool is not Tool.RESCHEDULE:
        return Action("handoff", why=f"no_route:{tool}")

    new_day = f.date if not isinstance(f.date, str) else None
    new_slot = f.slot if f.slot != "unknown" else None

    if f.time_hint in ("night", "ask"):  # never guessed, never confirmed: say what we can do and ask
        kind: Kind = "night_time" if f.time_hint == "night" else "ask_ampm"
        return Action(kind, new_day or ctx.partial_day, None, f.time_hint)

    if (
        date_reason in BAD_DATE_REASONS and new_day is None
    ):  # a day outside the window, whatever else was said
        return Action("invalid_date", None, new_slot, date_reason)

    if ctx.stage == "confirming" and ctx.proposal is not None:
        day = new_day or ctx.proposal.day
        slot = new_slot or ctx.proposal.slot
        if (day, slot) != (ctx.proposal.day, ctx.proposal.slot):
            return _gone(ctx, day, slot) or Action("propose", day, slot, "changed_proposal")
        if f.confirmation == "yes":
            return _gone(ctx, day, slot) or Action("write", day, slot, "confirmed")  # rechecked just before
        if f.confirmation == "no":
            return Action("ask_when", why="declined")
        return _unclear(ctx)

    have_day = new_day or ctx.partial_day
    have_slot = new_slot or ctx.partial_slot
    if have_day is not None and have_slot is not None:
        if ctx.booked is not None:
            if (have_day, have_slot) == (ctx.booked.day, ctx.booked.slot):
                return Action("ack_booked", why="already_booked")
            if ctx.changes_used >= 1 or ctx.booked.day <= ctx.today or have_day <= ctx.today:
                return Action("handoff_change", why="change_not_automatic")
        return _gone(ctx, have_day, have_slot) or Action("propose", have_day, have_slot, "details_complete")
    if have_day is not None:
        if have_day == ctx.today and not ctx.slots_left:
            return Action("none_today", why="no_slot_left")
        return Action("ask_slot", have_day, None, "have_day")
    if have_slot is not None:
        return Action("ask_day", None, have_slot, "have_slot")
    if date_reason in BAD_DATE_REASONS:
        return Action("invalid_date", why=date_reason)
    if date_reason in ("multiple_dates", "weekday_is_today", "ambiguous_kal"):
        return Action("ask_day", why=date_reason)
    if ctx.stage == "booked":
        return Action("ack_booked", why="nothing_new")
    return _unclear(ctx)


def _gone(ctx: Context, day: date, slot: str) -> Action | None:
    """A same-day slot past its cutoff (or a Sunday today) cannot be booked. None when it still can."""
    if day != ctx.today or slot in ctx.slots_left:
        return None
    if not ctx.slots_left:
        return Action("none_today", why="no_slot_left")
    return Action("slot_passed", day, None, "past_cutoff")


def _prepaid_step(ctx: Context, f: SafeFields, date_reason: str, claim: str | None = None) -> Action | None:
    """We asked "pay online or another slot?" (offer) or "switch to prepaid, yes?" (confirm). None when the
    customer named a day or slot instead."""
    if (
        not isinstance(f.date, str)
        or f.slot != "unknown"
        or f.time_hint != "none"
        or date_reason in BAD_DATE_REASONS
    ):
        return None
    if ctx.pay_stage == "confirm":
        if f.confirmation == "yes":
            return Action("pay_write", why="confirmed")
        if f.confirmation == "no":
            return Action("ask_when", why="declined_prepaid")
        return _unclear(ctx, "propose_prepaid")
    if f.payment == "prepaid" or claim == "payment":
        return Action("propose_prepaid", why="chose_online")  # a choice is not yet a confirmation
    if f.confirmation == "no":
        return Action("ask_when", why="declined_prepaid")
    return _unclear(ctx, "offer_prepaid")


def _address_progress(ctx: Context, view: AddressView) -> Action:
    if view.pincode_problem in ("invalid", "not_served"):
        if ctx.bad_pincodes + 1 >= MAX_BAD_PINCODES:
            return Action("handoff", why="bad_pincode_limit")
        return Action(
            "bad_pincode" if view.pincode_problem == "invalid" else "pincode_not_served",
            why=view.pincode_problem,
        )
    if view.pincode_problem == "unverified":
        return Action(
            "pincode_pending", why="pincode_unverified"
        )  # TMS down: kept, checked again, never guessed
    if view.missing:
        return Action("ask_address", why="missing:" + ",".join(view.missing))
    return Action("confirm_new_address", why="ready")


REPEATS: frozenset[str] = frozenset({"clarify", "offer_prepaid", "propose_prepaid"})  # asked again: counted


def _unclear(ctx: Context, repeat: Kind = "clarify") -> Action:
    if ctx.unclear + 1 >= MAX_UNCLEAR + 1 or (ctx.reworded and ctx.last_key == repeat):
        return Action("handoff", why="not_understood")
    return Action(repeat, why="no_usable_details")
