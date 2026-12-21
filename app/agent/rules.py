"""Business rules as plain functions, outside the graph. Code checks the rules (hard rule 5)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

SLOTS = ("morning", "afternoon", "evening")
MAX_DAYS_AHEAD = 3

Violation = Literal["past", "out_of_window", "sunday", "bad_slot"]


class RuleViolation(Exception):
    def __init__(self, reason: Violation) -> None:
        super().__init__(reason)
        self.reason = reason


def validate_reattempt(day: date, slot: str, today: date) -> None:
    """Today to today+3 (IST), never a Sunday, slot morning/afternoon/evening. Raises RuleViolation."""
    if slot not in SLOTS:
        raise RuleViolation("bad_slot")
    if day < today:
        raise RuleViolation("past")
    if day > today + timedelta(days=MAX_DAYS_AHEAD):
        raise RuleViolation("out_of_window")
    if day.weekday() == 6:
        raise RuleViolation("sunday")
