"""Spelling slips in days and times: "tday", "2day", "tmrw", "saterday", "evng", "afternon", "kl", "shyam".

A word list for the short ones (a short word has too many near neighbours to guess) and careful fuzzy matching
for the long ones: the word must be at least 6 letters, start with the same letter, be one or two edits from a
day or slot word, and not be an ordinary word of its own. Only Latin words are touched, and only the copy of the
text that dates, slots and clock times are read from: opt-out, yes/no and claims see the customer's own words.
A wrong guess cannot book anything: the customer is always asked to confirm the day and slot first.
"""

# ruff: noqa: E501
from __future__ import annotations

import difflib

import regex

# short slips, written out: lower-case word -> what it means
_EXACT: dict[str, str] = {
    "tday": "today", "tdy": "today", "2day": "today", "todya": "today", "toady": "today", "todai": "today",
    "tonight": "today evening", "tonite": "today evening", "2nite": "today evening", "tnite": "today evening",
    "tonit": "today evening", "tonigt": "today evening",
    "tmrw": "tomorrow", "tmr": "tomorrow", "tmrrw": "tomorrow", "tmorrow": "tomorrow", "2morrow": "tomorrow",
    "2mrw": "tomorrow", "2moro": "tomorrow", "tomoro": "tomorrow", "tomorow": "tomorrow", "tommorow": "tomorrow",
    "tommorrow": "tomorrow", "tomorrw": "tomorrow", "tomrw": "tomorrow", "tomm": "tomorrow",
    "kl": "kal", "kll": "kal", "prso": "parso", "parson": "parso",
    "evng": "evening", "evning": "evening", "evenin": "evening", "eve": "evening", "eveing": "evening",
    "evnng": "evening", "evenig": "evening", "evneing": "evening",
    "mrng": "morning", "mornin": "morning", "mrning": "morning", "morng": "morning", "mornng": "morning",
    "morn": "morning", "mng": "morning",
    "afternon": "afternoon", "aftrnoon": "afternoon", "afternn": "afternoon", "aftnoon": "afternoon",
    "afternoo": "afternoon", "aftn": "afternoon", "noon": "afternoon", "afternooon": "afternoon",
    "shyam": "shaam", "shaam": "shaam", "saam": "shaam", "subha": "subah", "subh": "subah",
    "saterday": "saturday", "saturdy": "saturday", "satuday": "saturday", "sturday": "saturday",
    "satarday": "saturday", "sundy": "sunday", "mnday": "monday", "tusday": "tuesday", "tuesdy": "tuesday",
    "wensday": "wednesday", "wednsday": "wednesday", "wedensday": "wednesday", "thrusday": "thursday",
    "thursdy": "thursday", "firday": "friday", "fryday": "friday", "firdy": "friday",
}  # fmt: skip
# the words the long-word matcher may land on
_TARGETS = (
    "tomorrow", "morning", "afternoon", "evening", "saturday", "sunday", "monday", "tuesday",
    "wednesday", "thursday", "friday",
)  # fmt: skip
# ordinary words that sit within an edit or two of a target: never "corrected"
_REAL_WORDS = frozenset({
    "mourning", "evenings", "mornings", "mondays", "tuesdays", "fridays", "sundays", "saturdays", "afternoons",
    "yesterday", "tomorrows", "mooring", "morbid", "eventing", "evenly", "morning's", "satellite", "saturn",
    "weekday", "weekdays", "weekend", "weekends", "wednesdays", "thursdays", "monday's",
})  # fmt: skip
_WORD = regex.compile(r"[A-Za-z0-9]+")
_MIN_FUZZY = 6


def _fuzzy(word: str) -> str | None:
    if len(word) < _MIN_FUZZY or word in _REAL_WORDS or word in _TARGETS:
        return None
    best: str | None = None
    for target in _TARGETS:
        if word[0] != target[0] or abs(len(word) - len(target)) > 2:
            continue
        ratio = difflib.SequenceMatcher(None, word, target).ratio()
        if ratio >= 0.84 and (best is None or ratio > difflib.SequenceMatcher(None, word, best).ratio()):
            best = target
    return best


def fix_typos(text: str) -> str:
    """The same text with slipped day and time words spelled properly. Everything else is left as it was."""

    def repair(m: regex.Match[str]) -> str:
        word = m.group(0)
        low = word.lower()
        if low in _EXACT:
            return str(_EXACT[low])
        if not low.isalpha():
            return str(word)
        return _fuzzy(low) or str(word)

    return str(_WORD.sub(repair, text))
