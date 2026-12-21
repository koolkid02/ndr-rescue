"""Parse a typed address locally: line1, landmark, city, pincode, and whether a house number is there.

Everything here is PII. The values live in AddressParts, which hides them from repr and logs;
code persists them behind an address id and never puts them in graph state.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from typing import Literal

import regex

from app.agent.resolve.cities import find_cities
from app.privacy import cues
from app.privacy import recognizers as rec
from app.privacy.scripts import normalize

PinFormat = Literal["none", "valid_format", "invalid_format", "ambiguous"]


@dataclass(frozen=True)
class AddressParts:
    line1: str | None = field(default=None, repr=False)
    landmark: str | None = field(default=None, repr=False)
    city: str | None = field(default=None, repr=False)
    pincode: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class AddressResult:
    parts: AddressParts
    pincode_format: PinFormat
    has_house_number: bool
    rule_ids: tuple[str, ...]


_PIN6 = regex.compile(r"(?<!\d)[1-9](?:[\s\-]?\d){5}(?!\d)")
_PIN5 = regex.compile(r"(?<!\d)[1-9]\d{4}(?!\d)")
_PIN_CUE_BEFORE = regex.compile(
    r"(?:pin\s?-?\s?code|pincode|pin|पिन\s?कोड|पिनकोड|पिन|பின்\s?கோடு|பின்கோடு|"
    r"పిన్\s?కోడ్|పిన్‌కోడ్|పిన్|ಪಿನ್\s?ಕೋಡ್|ಪಿನ್ಕೋಡ್|ಪಿನ್)\s*[:\-]?\s*$",
    regex.I,
)
# "pincode 5600": a pincode cue followed by a number that is not six digits is a bad pincode, not nothing
_PIN_CUE_NUMBER = regex.compile(
    r"(?:pin\s?-?\s?code|pincode|pin|पिन\s?कोड|पिनकोड|पिन|பின்\s?கோடு|பின்கோடு|"
    r"పిన్\s?కోడ్|పిన్‌కోడ్|పిన్|ಪಿನ್\s?ಕೋಡ್|ಪಿನ್ಕೋಡ್|ಪಿನ್)\s*[:\-]?\s*(\d{3,9})(?!\d)",
    regex.I,
)
_SCRUB = [regex.compile(p) for p in (rec.PHONE_RX, rec.AADHAAR_RX, rec.CARD_RX, rec.LONGNUM_RX)]
_CLAUSE = regex.compile(r"[,;.\n।]")


def _blank(text: str, start: int, end: int, *, brk: bool = True) -> str:
    fill = ("," if brk else " ") + " " * (end - start - 1)
    return text[:start] + fill + text[end:]


def _scrub_other_numbers(text: str) -> str:
    for rx in _SCRUB:
        for m in rx.finditer(text):
            text = text[: m.start()] + " " * (m.end() - m.start()) + text[m.end() :]
    return text


def _clean(s: str) -> str:
    return str(regex.sub(r"\s+", " ", s)).strip(" ,;.:-–\n")


def extract_address(text: str) -> AddressResult:
    t = normalize(text)
    s = _scrub_other_numbers(t)  # a phone number must not be read as a pincode
    rules: list[str] = []
    removals: list[tuple[int, int]] = []

    # pincode
    pin6 = list(_PIN6.finditer(s))
    values = {regex.sub(r"[\s\-]", "", m.group()) for m in pin6}
    pincode: str | None = None
    fmt: PinFormat = "none"
    if len(values) > 1:
        fmt = "ambiguous"
        rules.append("ADDR-PIN-AMBIG-01")
    elif values:
        (pincode,) = values
        fmt = "valid_format"
        rules.append("ADDR-PIN-OK-01")
    for m in pin6:
        cue = _PIN_CUE_BEFORE.search(s[: m.start()])
        removals.append((cue.start() if cue else m.start(), m.end()))

    if fmt == "none":
        bad = _PIN_CUE_NUMBER.search(s)
        if bad and len(bad.group(1)) != 6:
            fmt = "invalid_format"
            rules.append("ADDR-PIN-BAD-02")
            removals.append((bad.start(), bad.end()))

    # landmark (first one if several)
    lms = cues.find_landmarks(s)
    landmark = None
    if lms:
        first = lms[0]
        landmark = _clean(t[first.name.start : first.name.end])
        rules.append(first.name.rule_id)
        for lm in lms:
            removals.append((min(lm.cue_start, lm.name.start), max(lm.cue_end, lm.name.end)))

    # city (only if exactly one distinct city is named)
    cities = find_cities(s)
    names = {c[0] for c in cities}
    city = next(iter(names)) if len(names) == 1 else None
    if city:
        rules.append("ADDR-CITY-01")
    removals.extend((c[1], c[2]) for c in cities)

    cleaned = s
    for a, b in sorted(removals):
        cleaned = _blank(cleaned, a, b)

    # a five-digit number that is clearly meant as a pincode (cue, or an address around it)
    spans = [
        sp
        for sp in cues.find_address_spans(cleaned)
        if sp.rule_id != "ADDR-PREFIX-01" or any(c.isdigit() for c in cleaned[sp.start : sp.end])
    ]
    if fmt == "none":
        for m in _PIN5.finditer(cleaned):
            if _PIN_CUE_BEFORE.search(cleaned[: m.start()]) or spans or lms:
                fmt = "invalid_format"
                rules.append("ADDR-PIN-BAD-01")
                break
        if fmt == "none":  # the cue was already blanked out of `cleaned`, so check the original
            for m in _PIN5.finditer(s):
                if _PIN_CUE_BEFORE.search(s[: m.start()]):
                    fmt = "invalid_format"
                    rules.append("ADDR-PIN-BAD-01")
                    break
    for m in _PIN5.finditer(cleaned):
        if fmt == "invalid_format":
            cleaned = _blank(cleaned, m.start(), m.end())
    spans = [
        sp
        for sp in cues.find_address_spans(cleaned)
        if sp.rule_id != "ADDR-PREFIX-01" or any(c.isdigit() for c in cleaned[sp.start : sp.end])
    ]

    # line1: group address cues by the clause they end in, then cut from the first cue to the last
    ends = [m.end() for m in _CLAUSE.finditer(cleaned)]
    by_clause: dict[int, list[cues.CueSpan]] = {}
    for sp in spans:
        by_clause.setdefault(bisect_right(ends, sp.end - 1), []).append(sp)
    pieces = [
        _clean(t[min(sp.start for sp in group) : max(sp.end for sp in group)])
        for _, group in sorted(by_clause.items())
    ]
    line1 = ", ".join(p for p in pieces if p) or None
    if line1:
        rules.append("ADDR-LINE1-01")

    house = cues.has_house_number(cleaned)
    return AddressResult(
        AddressParts(line1=line1, landmark=landmark or None, city=city, pincode=pincode),
        fmt,
        house,
        tuple(dict.fromkeys(rules)),
    )
