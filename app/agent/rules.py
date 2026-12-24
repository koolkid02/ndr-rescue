"""Business rules as plain functions, outside the graph. Code checks the rules (hard rule 5)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

SLOTS = ("morning", "afternoon", "evening")
MAX_DAYS_AHEAD = 3

IST = ZoneInfo("Asia/Kolkata")
Violation = Literal["past", "out_of_window", "sunday", "bad_slot", "slot_passed"]


@dataclass(frozen=True)
class Cutoffs:
    """Latest IST time of day at which a same-day slot can still be booked. UNCONFIRMED defaults."""

    morning: time = time(8, 0)
    afternoon: time = time(11, 0)
    evening: time = time(15, 0)

    @classmethod
    def parse(cls, morning: str, afternoon: str, evening: str) -> Cutoffs:
        def one(v: str) -> time:
            h, m = v.strip().split(":")
            return time(int(h), int(m))

        return cls(one(morning), one(afternoon), one(evening))

    def for_slot(self, slot: str) -> time:
        return {"morning": self.morning, "afternoon": self.afternoon, "evening": self.evening}[slot]


DEFAULT_CUTOFFS = Cutoffs()


def slots_left_today(now: datetime, cutoffs: Cutoffs = DEFAULT_CUTOFFS) -> tuple[str, ...]:
    """Slots that can still be booked for today: those whose cutoff has not been reached (IST).
    Nothing on a Sunday. A slot is gone from its cutoff time onward."""
    ist = now.astimezone(IST)
    if ist.weekday() == 6:
        return ()
    return tuple(s for s in SLOTS if ist.time() < cutoffs.for_slot(s))


class RuleViolation(Exception):
    def __init__(self, reason: Violation) -> None:
        super().__init__(reason)
        self.reason = reason


def validate_reattempt(
    day: date, slot: str, today: date, now: datetime | None = None, cutoffs: Cutoffs = DEFAULT_CUTOFFS
) -> None:
    """Today to today+3 (IST), never a Sunday, slot morning/afternoon/evening, and a same-day slot only
    before its cutoff when `now` is given. Raises RuleViolation."""
    if slot not in SLOTS:
        raise RuleViolation("bad_slot")
    if day < today:
        raise RuleViolation("past")
    if day > today + timedelta(days=MAX_DAYS_AHEAD):
        raise RuleViolation("out_of_window")
    if day.weekday() == 6:
        raise RuleViolation("sunday")
    if now is not None and day == today and slot not in slots_left_today(now, cutoffs):
        raise RuleViolation("slot_passed")


def parse_clock(value: str) -> time:
    """ "21:00" -> time(21, 0). Anything else is an error, so a typo in a setting stops the start-up."""
    hh, sep, mm = value.strip().partition(":")
    if not (
        sep and hh.isdigit() and mm.isdigit() and len(mm) == 2 and 0 <= int(hh) <= 23 and 0 <= int(mm) <= 59
    ):
        raise ValueError(f"not a time of day (use HH:MM): {value!r}")
    return time(int(hh), int(mm))


def in_quiet_hours(now: datetime, start: time, end: time) -> bool:
    """True if `now`, read in IST, falls in the quiet window [start, end). It may wrap midnight (21:00-09:00);
    start == end means there are no quiet hours."""
    t = now.astimezone(IST).time().replace(tzinfo=None)
    if start == end:
        return False
    return start <= t < end if start < end else t >= start or t < end
