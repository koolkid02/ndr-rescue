"""The 30 fresh phrasings stay understood (rules only). The set was written before the rules were finished and then
the missing forms were added by cause, so 30 of 30 is an optimistic number: it is a guard against going backwards."""

# ruff: noqa: E501
from __future__ import annotations

from evals.ux_phrasings import PHRASINGS, check


def test_all_thirty_phrasings_are_still_understood() -> None:
    misses = [(lang, text) for lang, text, expect in PHRASINGS if not check(text, expect)]
    assert len(PHRASINGS) == 30 and misses == []
