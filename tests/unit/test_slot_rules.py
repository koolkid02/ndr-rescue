"""Same-day slot cutoffs (IST). The defaults are UNCONFIRMED with Dellivery: see docs/decisions.md D17."""

from __future__ import annotations

from datetime import date, datetime, time

import pytest

from app.agent.rules import Cutoffs, RuleViolation, slots_left_today, validate_reattempt
from tests.integration.helpers import ist

MON, SUN = date(2026, 12, 21), date(2026, 12, 27)
ALL = ("morning", "afternoon", "evening")


def at(h: int, m: int = 0, day: date = MON) -> datetime:
    return ist(day, h, m)


@pytest.mark.parametrize(
    ("h", "m", "left"),
    [
        (0, 0, ALL), (7, 59, ALL), (8, 0, ("afternoon", "evening")), (10, 59, ("afternoon", "evening")),
        (11, 0, ("evening",)), (14, 59, ("evening",)), (15, 0, ()), (21, 0, ()), (23, 59, ()),
    ],
)  # fmt: skip
def test_a_slot_is_gone_from_its_cutoff_time_onward(h: int, m: int, left: tuple[str, ...]) -> None:
    assert slots_left_today(at(h, m)) == left


def test_nothing_is_left_on_a_sunday() -> None:
    assert slots_left_today(at(6, 0, SUN)) == ()


def test_the_cutoffs_can_be_configured() -> None:
    late = Cutoffs.parse("09:30", "13:00", "17:00")
    assert slots_left_today(at(9, 29), late) == ALL
    assert slots_left_today(at(16, 59), late) == ("evening",)
    assert late.afternoon == time(13, 0)


def test_the_clock_is_read_in_ist_not_utc() -> None:
    # 20:00 UTC on Monday is 01:30 on Tuesday in India: Tuesday's slots are all still ahead
    assert slots_left_today(datetime(2026, 12, 21, 20, 0, tzinfo=ist(MON, 0).tzinfo)) == ALL


def test_a_same_day_slot_past_its_cutoff_is_a_violation() -> None:
    with pytest.raises(RuleViolation) as e:
        validate_reattempt(MON, "morning", MON, at(9, 0))
    assert e.value.reason == "slot_passed"
    validate_reattempt(MON, "evening", MON, at(9, 0))  # still fine
    validate_reattempt(date(2026, 12, 22), "morning", MON, at(23, 0))  # a later day is never cut off
