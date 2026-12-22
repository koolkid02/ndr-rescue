"""Dates given as a day number ("24th", "24 tarikh", "24 ko", "24 तारीख") and every weekday name."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.agent.resolve.dates import resolve_date

MON = date(2026, 12, 21)  # the window is Mon 21 to Thu 24


@pytest.mark.parametrize(
    "text",
    ["24th", "on the 24th", "deliver on the 24th please", "24 tarikh", "24 tareekh ko", "24 ko", "24 को",
     "24 तारीख", "24 तारीख को", "24ஆம் தேதி", "24 தேதி", "24ஆம் தேதிக்கு", "24వ తేదీ", "on 24"],
)  # fmt: skip
def test_a_day_number_is_a_date_in_this_month(text: str) -> None:
    r = resolve_date(text, MON)
    assert r.value == date(2026, 12, 24), r


@pytest.mark.parametrize(
    ("text", "reason"),
    [("25th", "out_of_window"), ("30 tarikh", "out_of_window"), ("27 ko", "sunday_or_out"),
     ("1st", "out_of_window"), ("20th", "out_of_window"), ("on the 31st", "out_of_window"),
     ("30 तारीख", "out_of_window")],
)  # fmt: skip
def test_a_day_number_outside_the_window_says_so(text: str, reason: str) -> None:
    r = resolve_date(text, MON)
    assert not isinstance(r.value, date) and r.reason in ("out_of_window", "sunday"), r


@pytest.mark.parametrize(
    "text",
    ["Flat 24", "house no 24", "24th floor", "24th main road", "24th cross", "Rs 24", "₹24 only", "24 rupees",
     "pincode 560024", "5 baje", "at 24:00", "24 items", "sector 24", "plot 24, gali 3", "I paid 24",
     "ordered 24 days ago"],
)  # fmt: skip
def test_house_numbers_amounts_and_times_are_not_dates(text: str) -> None:
    assert not isinstance(resolve_date(text, MON).value, date), text


def _today_for(weekday: int) -> date:
    """A Monday-based date whose NEXT day is `weekday`, so that day is inside the window."""
    return MON + timedelta(days=(weekday - 1) % 7)


NAMES = {
    0: ["Monday", "mon", "somvar", "somwar", "सोमवार", "सोम को", "som ko", "திங்கள்", "திங்கட்கிழமை",
        "திங்கள்கிழமை"],
    1: ["Tuesday", "tue", "tues", "mangalvar", "mangalwar", "मंगलवार", "मंगल को", "mangal ko", "செவ்வாய்",
        "செவ்வாய்க்கிழமை"],
    2: ["Wednesday", "wed", "budhvar", "budhwar", "बुधवार", "बुध को", "budh ko", "புதன்", "புதன்கிழமை"],
    3: ["Thursday", "thu", "thur", "thurs", "guruvar", "guruwar", "veervar", "brihaspativar", "गुरुवार",
        "वीरवार", "बृहस्पतिवार", "गुरु को", "guru ko", "வியாழன்", "வியாழக்கிழமை"],
    4: ["Friday", "fri", "shukravar", "shukrawar", "शुक्रवार", "शुक्र को", "shukra ko", "வெள்ளி",
        "வெள்ளிக்கிழமை"],
    5: ["Saturday", "sat", "shanivar", "shaniwar", "शनिवार", "शनि को", "shani ko", "சனி", "சனிக்கிழமை"],
}  # fmt: skip


@pytest.mark.parametrize(("weekday", "name"), [(w, n) for w, ns in NAMES.items() for n in ns])
def test_every_weekday_name_resolves_to_that_day(weekday: int, name: str) -> None:
    today = _today_for(weekday)
    r = resolve_date(f"{name} ko bhej dena" if "ko" not in name else name, today)
    assert r.value == today + timedelta(days=1), (name, r)


@pytest.mark.parametrize(
    "name",
    ["Sunday", "sun", "ravivar", "raviwar", "itwar", "रविवार", "इतवार", "ஞாயிறு", "ஞாயிற்றுக்கிழமை"],
)
def test_every_sunday_name_is_recognised_and_never_offered(name: str) -> None:
    r = resolve_date(name, date(2026, 12, 26))  # Saturday: Sunday is tomorrow
    assert not isinstance(r.value, date) and r.reason == "sunday", (name, r)


def test_a_name_that_is_a_person_is_not_a_weekday() -> None:
    assert not isinstance(resolve_date("Ravi ko dena", MON).value, date)
