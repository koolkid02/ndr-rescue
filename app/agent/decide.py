"""What to do with one customer message. A plain function: no I/O, no model, easy to test.

Inputs are safe fields only (resolved dates, slots, intents) plus what the conversation already
agreed. The graph's act node performs whatever this returns; nothing here touches the TMS.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal

from app.agent.resolve.resolver import SafeFields

Kind = Literal[
    "opt_out", "handoff", "handoff_change", "propose", "write", "ask_when", "ask_day", "ask_slot",
    "invalid_date", "clarify", "ack_booked", "checking", "no_reply",
]  # fmt: skip

SLICE_REASONS = frozenset({"CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED"})
MAX_UNCLEAR = 2
BAD_DATE_REASONS = frozenset({"out_of_window", "sunday", "past"})


@dataclass(frozen=True)
class Booked:
    day: date
    slot: str


@dataclass(frozen=True)
class Context:
    reason_code: str
    stage: Literal["asking", "confirming", "writing", "booked", "handoff", "opted_out"]
    today: date
    proposal: Booked | None = None
    partial_day: date | None = None
    partial_slot: str | None = None
    booked: Booked | None = None
    changes_used: int = 0
    unclear: int = 0


@dataclass(frozen=True)
class Action:
    kind: Kind
    day: date | None = None
    slot: str | None = None
    why: str = ""  # a rule or reason name, never customer words


def decide(ctx: Context, f: SafeFields, date_reason: str, *, blocked: bool = False) -> Action:
    if ctx.stage == "opted_out":
        return Action("no_reply", why="opted_out")
    if f.opt_out == "opt_out":
        return Action("opt_out", why="stop")  # STOP always wins, whatever else the message says
    if blocked:
        return Action("handoff", why="guard_blocked")  # nothing about the text is trusted
    if f.opt_out == "unknown":
        return Action("handoff", why="ambiguous_stop")  # a person decides, we never guess
    if ctx.stage == "handoff":
        return Action("no_reply", why="with_desk")
    if ctx.stage == "writing":
        return Action("checking", why="write_unsettled")  # never say "done" until the TMS shows it
    if ctx.reason_code not in SLICE_REASONS:
        return Action("handoff", why="not_automated_yet")

    new_day = f.date if not isinstance(f.date, str) else None
    new_slot = f.slot if f.slot != "unknown" else None

    if ctx.stage == "confirming" and ctx.proposal is not None:
        day = new_day or ctx.proposal.day
        slot = new_slot or ctx.proposal.slot
        if (day, slot) != (ctx.proposal.day, ctx.proposal.slot):
            return Action("propose", day, slot, "changed_proposal")  # new details: confirm those instead
        if f.confirmation == "yes":
            return Action("write", day, slot, "confirmed")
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
        return Action("propose", have_day, have_slot, "details_complete")
    if have_day is not None:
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


def _unclear(ctx: Context) -> Action:
    if ctx.unclear + 1 >= MAX_UNCLEAR + 1:
        return Action("handoff", why="not_understood")
    return Action("clarify", why="no_usable_details")
