"""Clock times in a message ("5 baje", "5 pm", "17:30", "12 am") mapped to a delivery slot.

We deliver in slots, never at exact times, so a time is only ever used to pick a slot, and the reply
never repeats it. Mapping (IST, by the hour the customer means): 06:00-11:59 morning, 12:00-16:59
afternoon, 17:00-20:59 evening, anything else is night, which we do not serve.

A bare hour 1-5 is read as the afternoon or evening ("5 baje" is 5 pm); a bare hour 6-12 could be either
half of the day, so it is "ask" unless a slot word says which. Ranges, several times, or a time that
contradicts the slot word are "ask" too. Nothing here guesses.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import regex

from app.privacy.scripts import normalize

Hint = Literal["none", "mapped", "night", "ask"]

_WORD_HOURS = {"morning": "am", "afternoon": "pm", "evening": "pm", "night": "pm"}  # what a slot word implies

_HOUR = r"(?P<h>\d{1,2})(?::(?P<m>[0-5]\d))?"
_MARK = r"(?P<ap>a\.?m\.?|p\.?m\.?)(?![a-z])"
_BAJE = r"(?P<baje>baje|bje|बजे|बजकर|மணிக்கு|மணி|o'?clock|oclock)(?![\w])"
_NUM = r"\d{1,2}(?::[0-5]\d)?"
_RANGE = regex.compile(
    rf"(?<![\w/:.]){_NUM}\s*(?:a\.?m\.?|p\.?m\.?)?\s*(?:-|–|—|to|se|से|முதல்)\s*{_NUM}\s*"
    rf"(?:a\.?m\.?|p\.?m\.?|baje|bje|बजे|மணி|o'?clock)",
    regex.I,
)
_TIMES = [
    regex.compile(rf"(?<![\w/:.-]){_HOUR}\s*{_MARK}", regex.I),  # 5 pm, 5:30pm, 12 am
    regex.compile(rf"(?<![\w/:.-]){_HOUR}\s*{_BAJE}", regex.I),  # 5 baje, 5 बजे, 5 மணி
    regex.compile(r"(?<![\w/:.-])(?P<h>[01]?\d|2[0-3]):(?P<m>[0-5]\d)(?![\w:])", regex.I),  # 17:30
    regex.compile(
        r"(?<![\w/:.-])(?:at|around|by|tak)\s+(?P<h>\d{1,2})(?![\d/:.-]|\s*(?:days?|din|दिन|நாள்))", regex.I
    ),
]


@dataclass(frozen=True)
class ClockResolution:
    hint: Hint
    slot: str | None  # set only when hint == "mapped"
    rule_id: str


def slot_for_hour(hour: int) -> str:
    """The slot for a 24-hour clock hour, or "night"."""
    if 6 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 21:
        return "evening"
    return "night"


def resolve_clock(text: str, word_slot: str | None) -> ClockResolution:
    """`word_slot` is the slot a word in the message names (morning, afternoon, evening, night) or None."""
    t = normalize(text).lower()
    if _RANGE.search(t):
        return ClockResolution("ask", None, "CLOCK-RANGE-01")
    found: dict[tuple[int, int], regex.Match[str]] = {}
    for rx in _TIMES:
        for m in rx.finditer(t):
            if not any(m.start() < o.end() and o.start() < m.end() for o in found.values()):
                found[(m.start(), m.end())] = m
    if not found:
        if word_slot == "night":
            return ClockResolution("night", None, "CLOCK-NIGHT-WORD-01")
        return ClockResolution("none", None, "CLOCK-NONE-01")
    if word_slot == "night":
        return ClockResolution("night", None, "CLOCK-NIGHT-WORD-01")  # "raat 8 baje": we said what we do
    hours: set[int | None] = set()
    for m in found.values():
        hours.add(_hour24(m, word_slot))
    if len(hours) > 1 or None in hours:
        return ClockResolution("ask", None, "CLOCK-AMBIGUOUS-01")
    (hour,) = hours
    assert hour is not None
    slot = slot_for_hour(hour)
    if word_slot not in (None, "night") and word_slot != slot:
        return ClockResolution("ask", None, "CLOCK-CONFLICT-01")  # "morning 5 pm"
    if slot == "night":
        return ClockResolution("night", None, "CLOCK-NIGHT-01")
    return ClockResolution("mapped", slot, "CLOCK-MAP-01")


def _hour24(m: regex.Match[str], word_slot: str | None) -> int | None:
    """The 24-hour hour the customer means, or None when we cannot tell."""
    h, groups = int(m.group("h")), m.groupdict()
    mark = (groups.get("ap") or "").replace(".", "")
    if h > 23:
        return None
    if mark:
        if not 1 <= h <= 12:
            return None
        return h % 12 + (12 if mark == "pm" else 0)
    if h >= 13 or h == 0:  # 24-hour clock: 17:30, 00:30
        return h
    # 1-12 with no am/pm: the slot word decides, else the hour does
    if word_slot in _WORD_HOURS:
        pm = _WORD_HOURS[word_slot] == "pm"
        if word_slot == "afternoon" and h == 12:
            return 12
        return h % 12 + (12 if pm else 0)
    if 1 <= h <= 5:
        return h + 12
    return None  # 6-12: could be either half of the day
