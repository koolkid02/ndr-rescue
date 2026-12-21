"""Hard rule 5: today to +3 days (IST), no Sundays. Ambiguous means unknown, never a guess."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app.agent.resolve.dates import resolve_date, today_ist

MON = date(2026, 12, 21)  # Sunday is the 27th
FRI = date(2026, 12, 25)  # tomorrow Sat, day after is Sunday, +3 is Monday the 28th


def d(day: int) -> date:
    return date(2026, 12, day)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("kal dopahar ko bhej do", d(22)),
        ("parso subah theek hai", d(23)),
        ("Main ghar pe nahi tha, parso subah theek hai", d(23)),
        ("Deliver tomorrow in the afternoon please", d(22)),
        ("Deliver day after tomorrow", d(23)),
        ("aaj shaam ko aa jao", d(21)),
        ("today evening", d(21)),
        ("Sorry phone band tha. kal dopahar ko bhej do", d(22)),
        ("yesterday I was out, deliver tomorrow", d(22)),
        ("Thursday please", d(24)),
        ("गुरुवार को आइए", d(24)),
        ("in 2 days", d(23)),
        ("2 din baad", d(23)),
        ("23/12", d(23)),
        ("23 december", d(23)),
        ("Dec 22", d(22)),
        ("२३/१२", d(23)),  # native digits
        ("कल शाम को भेज दीजिए", d(22)),
        ("परसों शाम में आ जाइए", d(23)),
        ("நாளை மாலை வாருங்கள்", d(22)),
        ("நாளை மறுநாள் மாலை அனுப்புங்கள்", d(23)),
        ("நாளை", d(22)),
    ],
)
def test_resolves_in_the_window(text: str, expected: date) -> None:
    r = resolve_date(text, MON)
    assert r.value == expected, r


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Friday please", "out_of_window"),  # +4
        ("Monday", "weekday_is_today"),  # today or next week? ask
        ("in 5 days", "out_of_window"),
        ("next week", "out_of_window"),
        ("agle hafte", "out_of_window"),
        ("29/12", "out_of_window"),
        ("20/12", "past"),
        ("kal main ghar pe nahi tha", "ambiguous_kal"),  # "kal" is also yesterday
        ("kal nahi, parso aaiye", "multiple_dates"),  # never pick one of two
        ("kal ya parso", "multiple_dates"),
        ("Hello, are you there", "no_date"),
        ("", "no_date"),
        ("deliver at 2/3 baje", "no_date"),  # a time range is not a date
        ("31/02", "no_date"),  # not a real date
    ],
)
def test_unknown_with_a_reason(text: str, reason: str) -> None:
    r = resolve_date(text, MON)
    assert r.value == "unknown" and r.reason == reason, r


@pytest.mark.parametrize(
    ("text", "expected", "reason"),
    [
        ("kal", d(26), "ok"),
        ("parso", "unknown", "sunday"),  # the 27th is a Sunday
        ("Sunday", "unknown", "sunday"),
        ("Monday", d(28), "ok"),  # +3 is the last allowed day
        ("in 3 days", d(28), "ok"),
        ("in 4 days", "unknown", "out_of_window"),
        ("28/12", d(28), "ok"),
        ("25/12", d(25), "ok"),
        ("aaj", d(25), "ok"),
        ("Tuesday", "unknown", "out_of_window"),
    ],
)
def test_boundaries_from_a_friday(text: str, expected: date | str, reason: str) -> None:
    r = resolve_date(text, FRI)
    assert r.value == expected and r.reason == reason, r


def test_today_is_taken_in_ist() -> None:
    late_utc = datetime(2026, 12, 21, 20, 0, tzinfo=UTC)  # 01:30 on the 22nd in India
    assert today_ist(late_utc) == date(2026, 12, 22)


def test_a_year_is_assumed_and_rolls_over() -> None:
    assert resolve_date("1 jan", date(2026, 12, 30)).value == date(2027, 1, 1)


def test_reasons_never_contain_the_customers_words() -> None:
    r = resolve_date("meri gali number 42 mein kal nahi", MON)
    assert "42" not in repr(r) and "gali" not in repr(r)
