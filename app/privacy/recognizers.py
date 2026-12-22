"""Presidio recognizers for Indian PII. All local, pattern and cue based.

Each result carries a stable rule id so every detection can be explained. The Presidio
pattern name is the rule id for pattern recognizers; cue recognizers put it in
recognition_metadata.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

import regex
from presidio_analyzer import (
    EntityRecognizer,
    Pattern,
    PatternRecognizer,
    RecognizerRegistry,
    RecognizerResult,
)

from app.privacy import cues, places

PHONE = "PHONE_NUMBER"
PINCODE = "IN_PINCODE"
UPI = "UPI_ID"
EMAIL = "EMAIL_ADDRESS"
URL = "URL"
GEO = "COORDINATES"
ID_NUMBER = "ID_NUMBER"
PERSON = "PERSON"
ADDRESS = "ADDRESS"
LANDMARK = "LANDMARK"
OTP = "OTP"
PLACE = "PLACE"

_D = r"[\s.\-]?"  # optional separator between digits

# Shared with the address parser, which blanks these out before looking for a pincode.
PHONE_RX = rf"(?<!\d)(?:(?:\+|00)?91{_D}|0)?[6-9](?:{_D}\d){{9}}(?!\d)"
AADHAAR_RX = r"(?<!\d)[2-9]\d{3}[\s\-]?\d{4}[\s\-]?\d{4}(?!\d)"
CARD_RX = r"(?<!\d)(?:\d[\s\-]?){12,18}\d(?!\d)"
LONGNUM_RX = r"(?<!\d)\d{7,}(?!\d)"


def _pattern(entity: str, name: str, rule_id: str, rx: str, score: float = 0.9) -> PatternRecognizer:
    return PatternRecognizer(
        supported_entity=entity,
        name=name,
        patterns=[Pattern(rule_id, rx, score)],
        supported_language="en",
    )


def _pattern_recognizers() -> list[PatternRecognizer]:
    return [
        _pattern(
            PHONE, "in_mobile", "PH-IN-01", rf"(?<!\d)(?:(?:\+|00)?91{_D}|0)?[6-9](?:{_D}\d){{9}}(?!\d)"
        ),
        _pattern(PHONE, "in_landline", "PH-IN-02", r"(?<!\d)0\d{2,4}[\s\-]?\d{6,8}(?!\d)", 0.8),
        _pattern(PINCODE, "in_pin6", "PIN-IN-01", r"(?<!\d)[1-9](?:[\s\-]?\d){5}(?!\d)", 0.85),
        _pattern(PINCODE, "in_pin5", "PIN-IN-02", r"(?<!\d)[1-9]\d{4}(?!\d)", 0.7),
        _pattern(
            UPI,
            "upi",
            "UPI-01",
            r"(?<![\w.@\-])[\w.\-]{2,}@[a-z][a-z0-9]{1,}(?![\w]*\.[a-z0-9])",
        ),
        _pattern(EMAIL, "email", "EML-01", r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+"),
        _pattern(
            URL,
            "url",
            "URL-01",
            r"(?:https?://|www\.)\S+|(?:maps\.app\.goo\.gl|goo\.gl/maps|g\.co/kgs|maps\.google\.\w+)\S*",
        ),
        _pattern(
            GEO,
            "geo",
            "GEO-01",
            r"[-+]?\d{1,3}\.\d{3,}\s*[,;]\s*[-+]?\d{1,3}\.\d{3,}",
        ),
        _pattern(ID_NUMBER, "aadhaar", "ID-AADHAAR-01", AADHAAR_RX),
        _pattern(ID_NUMBER, "pan", "ID-PAN-01", r"(?<![\w])[A-Z]{5}\d{4}[A-Z](?![\w])"),
        _pattern(ID_NUMBER, "ifsc", "ID-IFSC-01", r"(?<![\w])[A-Z]{4}0[A-Z0-9]{6}(?![\w])"),
        _pattern(
            ID_NUMBER,
            "gstin",
            "ID-GSTIN-01",
            r"(?<![\w])\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z](?![\w])",
        ),
        _pattern(ID_NUMBER, "voter", "ID-VOTER-01", r"(?<![\w])[A-Z]{3}\d{7}(?![\w])"),
        _pattern(ID_NUMBER, "card", "ID-CARD-01", CARD_RX, 0.85),
        _pattern(ID_NUMBER, "longnum", "ID-LONGNUM-01", LONGNUM_RX, 0.6),
    ]


class CueRecognizer(EntityRecognizer):
    """Wraps a cue finder from app.privacy.cues as a Presidio recognizer."""

    def __init__(self, name: str, entity: str, finder: Callable[[str], list[cues.CueSpan]]) -> None:
        super().__init__(supported_entities=[entity], name=name, supported_language="en")
        self._entity = entity
        self._finder = finder

    def load(self) -> None:
        pass

    def analyze(self, text: str, entities, nlp_artifacts=None) -> list[RecognizerResult]:  # type: ignore[no-untyped-def]
        return [
            RecognizerResult(
                self._entity,
                s.start,
                s.end,
                0.85,
                recognition_metadata={"rule_id": s.rule_id},
            )
            for s in self._finder(text)
        ]


_OTP_WORD = r"(?:otp|o\.t\.p|ओटीपी|ஓடிபி|ఓటీపీ|ಒಟಿಪಿ|verification\s+code|one[\s-]time\s+(?:password|code))"
_OTP_RX = [
    regex.compile(rf"(?<![\w]){_OTP_WORD}(?![\w])[^\d\n]{{0,25}}(?P<d>(?<!\d)\d{{4,8}}(?!\d))", regex.I),
    regex.compile(rf"(?P<d>(?<!\d)\d{{4,8}}(?!\d))[^\d\n]{{0,25}}(?<![\w]){_OTP_WORD}(?![\w])", regex.I),
]


def find_otp_spans(text: str) -> list[cues.CueSpan]:
    """The digits of a one-time code next to the word "OTP". They are an OTP, not a pincode."""
    return [cues.CueSpan(m.start("d"), m.end("d"), "OTP-01") for rx in _OTP_RX for m in rx.finditer(text)]


def find_name_spans(text: str) -> list[cues.CueSpan]:
    return cues.find_name_cue_spans(text) + places.find_handover_names(text)


def build_registry() -> RecognizerRegistry:
    registry = RecognizerRegistry(supported_languages=["en"])
    for rec in _pattern_recognizers():
        registry.add_recognizer(rec)
    registry.add_recognizer(CueRecognizer("name_cue", PERSON, find_name_spans))
    registry.add_recognizer(CueRecognizer("address_cue", ADDRESS, cues.find_address_spans))
    registry.add_recognizer(CueRecognizer("landmark_cue", LANDMARK, cues.find_landmark_spans))
    registry.add_recognizer(CueRecognizer("otp", OTP, find_otp_spans))
    registry.add_recognizer(CueRecognizer("place", PLACE, places.find_place_spans))
    return registry


def order_name_recognizer(names: Sequence[str]) -> PatternRecognizer | None:
    """Matches the customer's own name from the order record: full name, then each part."""
    full: list[str] = []
    parts: list[str] = []
    for name in names:
        words = [w for w in regex.split(r"\s+", name.strip()) if w]
        if not words:
            continue
        full.append(r"\s+".join(regex.escape(w) for w in words))
        parts.extend(regex.escape(w) for w in words if len(w) >= 2)
    patterns: list[Pattern] = []
    if full:
        patterns.append(Pattern("NAME-ORDER-01", rf"(?<![\w])(?:{'|'.join(full)})(?![\w])", 0.95))
    if parts:
        patterns.append(
            Pattern("NAME-ORDER-02", rf"(?<![\w])(?:{'|'.join(dict.fromkeys(parts))})(?![\w])", 0.9)
        )
    if not patterns:
        return None
    return PatternRecognizer(
        supported_entity=PERSON, name="order_name", patterns=patterns, supported_language="en"
    )
