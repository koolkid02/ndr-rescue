"""The guard's masking step. Raw text goes in; SafeText and explainable decisions come out.

Fails closed: any error, any doubt, any leak found by the final self-check raises
GuardBlocked and nothing is returned. Exceptions never carry the text.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

import regex
import spacy
from presidio_analyzer import AnalyzerEngine, EntityRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NlpArtifacts, NlpEngine

from app.privacy import recognizers as rec
from app.privacy.ner import IndicNER, NullNER
from app.privacy.safe_text import GuardBlocked, SafeText, _issue
from app.privacy.scripts import Lang, detect_language, normalize

logging.getLogger("presidio-analyzer").setLevel(logging.WARNING)

MAX_TURN_CHARS = 4000

_PLACEHOLDER = {
    rec.PHONE: "{phone}",
    rec.PINCODE: "{pincode}",
    rec.UPI: "{upi}",
    rec.EMAIL: "{email}",
    rec.URL: "{link}",
    rec.GEO: "{address}",
    rec.ID_NUMBER: "{id_number}",
    rec.PERSON: "{name}",
    rec.ADDRESS: "{address}",
    rec.LANDMARK: "{landmark}",
    rec.OTP: "{otp}",
    rec.PLACE: "{place}",
}
# When spans overlap, the earlier type in this list names the merged span.
_PRIORITY = [
    rec.PHONE, rec.OTP, rec.ID_NUMBER, rec.UPI, rec.EMAIL, rec.URL, rec.PERSON,
    rec.GEO, rec.LANDMARK, rec.ADDRESS, rec.PLACE, rec.PINCODE,
]  # fmt: skip
_NER_TYPES = {"PERSON": rec.PERSON, "LOCATION": rec.ADDRESS, "ADDRESS": rec.ADDRESS}


@dataclass(frozen=True)
class Decision:
    """What was found and why. Never the value itself, so it is safe to log."""

    type: str
    rule_id: str
    detector: str  # regex, rules, order_record, ner
    count: int


@dataclass(frozen=True)
class MaskedMessage:
    text: SafeText
    language: Lang


@dataclass(frozen=True)
class TurnResult:
    messages: tuple[MaskedMessage, ...]
    language: Lang
    decisions: tuple[Decision, ...]


@dataclass(frozen=True)
class _Span:
    start: int
    end: int
    type: str


class _StubNlp(NlpEngine):
    """Presidio needs an NLP engine. Our recognizers are pattern based, so this one does nothing."""

    def load(self) -> None:
        pass

    def is_loaded(self) -> bool:
        return True

    def process_text(self, text: str, language: str) -> NlpArtifacts:
        return NlpArtifacts([], spacy.blank("xx")(""), [], [], self, language)

    def process_batch(self, texts, language, batch_size=1, n_process=1, **kwargs):  # type: ignore[no-untyped-def]
        for text in texts:
            yield text, self.process_text(text, language)

    def is_stopword(self, word: str, language: str) -> bool:
        return False

    def is_punct(self, word: str, language: str) -> bool:
        return False

    def get_supported_entities(self) -> list[str]:
        return []

    def get_supported_languages(self) -> list[str]:
        return ["en"]


@lru_cache(maxsize=1)
def _analyzer() -> AnalyzerEngine:
    return AnalyzerEngine(registry=rec.build_registry(), nlp_engine=_StubNlp(), supported_languages=["en"])


def _detector(rule_id: str) -> str:
    if rule_id.startswith("NAME-ORDER"):
        return "order_record"
    if rule_id.startswith(("NAME-CUE", "NAME-HANDOVER", "ADDR-", "LM-", "PLACE-")):
        return "rules"
    if rule_id.startswith("NER-"):
        return "ner"
    return "regex"


def _rule_id(r: RecognizerResult) -> str:
    if r.analysis_explanation is not None and r.analysis_explanation.pattern_name:
        return str(r.analysis_explanation.pattern_name)
    if r.recognition_metadata and "rule_id" in r.recognition_metadata:
        return str(r.recognition_metadata["rule_id"])
    return "UNKNOWN-01"


def _merge(spans: list[_Span], text: str) -> list[_Span]:
    merged: list[_Span] = []
    for s in sorted(spans, key=lambda s: (s.start, -s.end)):
        if merged:
            last = merged[-1]
            joined = s.start < last.end or (
                s.type == last.type and regex.fullmatch(r"[\s,;/\-]*", text[last.end : s.start])
            )
            if joined:
                kind = min(last.type, s.type, key=_PRIORITY.index)
                merged[-1] = _Span(last.start, max(last.end, s.end), kind)
                continue
        merged.append(s)
    return merged


_LEAKS = [
    ("SELF-DIGITS-01", regex.compile(r"\d{5,}")),
    ("SELF-DIGITS-02", regex.compile(r"(?:\d[\s.\-]?){9,}\d")),
    ("SELF-AT-01", regex.compile(r"@")),
    ("SELF-URL-01", regex.compile(r"https?://|www\.", regex.I)),
    ("SELF-GEO-01", regex.compile(r"\d{1,3}\.\d{4,}")),
]


def _self_check(masked: str, name_parts: Sequence[str]) -> None:
    flat = normalize(masked)
    for rule_id, rx in _LEAKS:
        if rx.search(flat):
            raise GuardBlocked(rule_id)
    for part in name_parts:
        if regex.search(rf"(?<![\w]){regex.escape(part)}(?![\w])", flat, regex.I):
            raise GuardBlocked("SELF-NAME-01")


def mask_turn(
    messages: Sequence[str],
    customer_name: str | None = None,
    *,
    aliases: Sequence[str] = (),
    ner: IndicNER | None = None,
) -> TurnResult:
    """Mask one turn (a burst of messages) as a single text, then split back per message.

    Masking the joined turn catches a phone number split across two messages.
    """
    try:
        return _mask_turn(messages, customer_name, aliases, ner or NullNER())
    except GuardBlocked:
        raise
    except Exception:
        raise GuardBlocked("ERR-UNEXPECTED") from None


def _mask_turn(
    messages: Sequence[str], customer_name: str | None, aliases: Sequence[str], ner: IndicNER
) -> TurnResult:
    if not all(isinstance(m, str) for m in messages):
        raise GuardBlocked("ERR-TYPE-01")
    if sum(len(m) for m in messages) > MAX_TURN_CHARS:
        raise GuardBlocked("LEN-01")

    norm = [normalize(m) for m in messages]
    joined = "\n".join(norm)
    bounds: list[tuple[int, int]] = []
    pos = 0
    for m in norm:
        bounds.append((pos, pos + len(m)))
        pos += len(m) + 1

    names = [n for n in (customer_name, *aliases) if n]
    found: list[tuple[_Span, str]] = []
    if joined.strip():
        ad_hoc: list[EntityRecognizer] = []
        order = rec.order_name_recognizer(names)
        if order is not None:
            ad_hoc.append(order)
        for r in _analyzer().analyze(
            text=joined, language="en", ad_hoc_recognizers=ad_hoc, return_decision_process=True
        ):
            found.append((_Span(r.start, r.end, r.entity_type), _rule_id(r)))
        for n in ner.find_entities(joined, detect_language(joined)):
            kind = _NER_TYPES.get(n.label)
            if kind is None:
                raise GuardBlocked("NER-UNKNOWN-LABEL")  # a label we cannot place is doubt
            found.append((_Span(n.start, n.end, kind), f"NER-{n.label}"))

    otp = [s for s, _ in found if s.type == rec.OTP]
    found = [  # the digits next to the word OTP are a one-time code, not a pincode
        (s, r)
        for s, r in found
        if not (s.type == rec.PINCODE and any(s.start < o.end and o.start < s.end for o in otp))
    ]

    decisions = Counter((s.type, rule, _detector(rule)) for s, rule in found)
    merged = _merge([s for s, _ in found], joined)

    out: list[MaskedMessage] = []
    for raw, norm_msg, (ms, me) in zip(messages, norm, bounds, strict=True):
        pieces: list[str] = []
        cursor = ms
        for s in merged:
            if s.end <= ms or s.start >= me:
                continue
            a, b = max(s.start, ms), min(s.end, me)
            pieces.append(raw[cursor - ms : a - ms])
            pieces.append(_PLACEHOLDER[s.type])
            cursor = b
        pieces.append(raw[cursor - ms :])
        masked = "".join(pieces)
        _self_check(masked, _name_parts(names))
        out.append(MaskedMessage(_issue(masked), detect_language(norm_msg)))
    _self_check("\n".join(str(m.text) for m in out), _name_parts(names))

    return TurnResult(
        messages=tuple(out),
        language=detect_language(joined),
        decisions=tuple(Decision(t, rule, det, n) for (t, rule, det), n in sorted(decisions.items())),
    )


def _name_parts(names: Sequence[str]) -> list[str]:
    return [w for n in names for w in regex.split(r"\s+", n.strip()) if len(w) >= 2]


def mask(raw: str, customer_name: str | None = None, **kw) -> SafeText:  # type: ignore[no-untyped-def]
    """Convenience for one message."""
    return mask_turn([raw], customer_name, **kw).messages[0].text
