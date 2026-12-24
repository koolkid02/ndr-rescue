"""Night is 21:00-09:00 IST by default and configurable; the window may wrap midnight."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

import pytest

from app.agent.rules import in_quiet_hours, parse_clock


def ist(h: int, m: int = 0) -> datetime:
    """An instant that is h:m on 24 Dec 2026 in IST (UTC+5:30)."""
    return datetime(2026, 12, 24, h, m, tzinfo=UTC) - timedelta(hours=5, minutes=30)


@pytest.mark.parametrize(
    ("h", "m", "quiet"),
    [(20, 59, False), (21, 0, True), (23, 30, True), (0, 0, True), (3, 15, True), (8, 59, True),
     (9, 0, False), (9, 1, False), (12, 0, False)],
)  # fmt: skip
def test_the_default_night_is_21_to_9_ist(h: int, m: int, quiet: bool) -> None:
    assert in_quiet_hours(ist(h, m), time(21, 0), time(9, 0)) is quiet


def test_a_window_inside_one_day_and_a_window_that_is_never_quiet() -> None:
    assert in_quiet_hours(ist(13), time(12, 0), time(14, 0)) and not in_quiet_hours(
        ist(15), time(12, 0), time(14, 0)
    )
    assert not in_quiet_hours(ist(3), time(0, 0), time(0, 0))  # start == end: no quiet hours


def test_the_time_is_read_in_ist_not_utc() -> None:
    utc_afternoon = datetime(2026, 12, 24, 16, 0, tzinfo=UTC)  # 21:30 IST
    assert in_quiet_hours(utc_afternoon, time(21, 0), time(9, 0))
    assert not in_quiet_hours(datetime(2026, 12, 24, 15, 0, tzinfo=UTC), time(21, 0), time(9, 0))  # 20:30 IST


def test_clock_settings_parse_and_bad_ones_are_an_error() -> None:
    assert parse_clock("21:00") == time(21, 0) and parse_clock(" 9:05 ") == time(9, 5)
    for bad in ("25:00", "9", "nine", "09:60", ""):
        with pytest.raises(ValueError):
            parse_clock(bad)
