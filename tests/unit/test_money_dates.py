"""A day attached to money ("salary comes on wednesday") is when the customer can pay, not a delivery day.

It means no cash now: the date is dropped and the payment verdict is no_cash. A delivery day in another
clause of the same message is kept.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.agent.resolve.resolver import resolve

TODAY = date(2026, 12, 21)  # a Monday

MONEY_DATES = [
    "salary comes on wednesday",
    "my salary will come on Wednesday",
    "salary wednesday ko aayegi",
    "paise wednesday ko aayenge",
    "tankhwah budhvar ko milegi",
    "salary milne ke baad, 24th ko",
    "payday is on the 24th",
    "I get paid on Tuesday",
    "money will come on Wednesday",
    "सैलरी बुधवार को आएगी",
    "पैसे बुधवार को मिलेंगे",
    "சம்பளம் புதன்கிழமை வரும்",
    "பணம் புதன்கிழமை வரும்",
]


@pytest.mark.parametrize("text", MONEY_DATES)
def test_a_money_date_is_no_cash_and_not_a_delivery_date(text: str) -> None:
    f = resolve(text, TODAY).safe
    assert f.date == "unknown", text
    assert f.payment == "no_cash", text


def test_a_delivery_day_in_another_clause_is_kept() -> None:
    f = resolve("salary comes on wednesday, deliver on tuesday", TODAY).safe
    assert f.payment == "no_cash" and f.date == date(2026, 12, 22)


@pytest.mark.parametrize(
    "text",
    ["deliver on wednesday", "wednesday evening please", "kal shaam aana", "I will pay online on wednesday"],
)
def test_ordinary_days_are_untouched(text: str) -> None:
    f = resolve(text, TODAY).safe
    assert f.date != "unknown" and f.payment != "no_cash"
