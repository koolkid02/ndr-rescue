"""Delivery slot: morning, afternoon or evening. Anything else is "unknown"."""

from __future__ import annotations

from dataclasses import dataclass

import regex

from app.agent.resolve.types import UNKNOWN, Slot, Unknown
from app.privacy.scripts import normalize

_LEX: list[tuple[str, str, bool]] = [
    (r"morning|subah|subha|savere|sabere|सुबह|सवेरे", "morning", False),
    (r"காலை|ఉదయం|ಬೆಳಿಗ್ಗೆ|ಬೆಳಗ್ಗೆ", "morning", True),
    (r"afternoon|dopahar|dupahar|dophar|दोपहर", "afternoon", False),
    (r"மதியம்|మధ్యాహ్నం|ಮಧ್ಯಾಹ್ನ", "afternoon", True),
    (r"evening|shaam|sham|saam|शाम", "evening", False),
    (r"மாலை|సాయంత్రం|ಸಂಜೆ", "evening", True),
    (r"night|raat|rat|रात", "night", False),  # not an offered slot
    (r"இரவு|రాత్రి|ರಾತ್ರಿ", "night", True),
]
_COMPILED = [
    (regex.compile(rf"(?<![\w])(?:{w})" + ("" if sfx else r"(?![\w])"), regex.I), slot)
    for w, slot, sfx in _LEX
]


@dataclass(frozen=True)
class SlotResolution:
    value: Slot | Unknown
    rule_id: str
    reason: str


def resolve_slot(text: str) -> SlotResolution:
    found: set[str] = set()
    for rx, slot in _COMPILED:
        if rx.search(normalize(text).lower()):
            found.add(slot)
    if found == {"night"}:
        return SlotResolution(UNKNOWN, "SLOT-NIGHT-01", "slot_not_offered")
    found.discard("night")
    if len(found) > 1:
        return SlotResolution(UNKNOWN, "SLOT-MULTI-01", "multiple_slots")
    if found:
        (slot,) = found
        return SlotResolution(slot, "SLOT-WORD-01", "ok")  # type: ignore[arg-type]
    return SlotResolution(UNKNOWN, "SLOT-NONE-01", "no_slot")  # a bare time like "5 baje" is not guessed
