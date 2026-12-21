"""Plug-in point for an Indic NER model. No model is installed yet.

Implement IndicNER and pass it to mask_turn(ner=...). Candidates to evaluate offline first:
Chitragupta (arunp0/chitragupta-pii-indic) and AI4Bharat IndicNER. Whatever is plugged in
runs locally; its output is only a list of spans, never sent anywhere.
"""

from __future__ import annotations

from typing import NamedTuple, Protocol


class NerSpan(NamedTuple):
    start: int
    end: int
    label: str  # "PERSON", "LOCATION", "ADDRESS"
    score: float


class IndicNER(Protocol):
    def find_entities(self, text: str, language: str) -> list[NerSpan]: ...


class NullNER:
    """Default: finds nothing. Names with no cue slip through until a real model is added."""

    def find_entities(self, text: str, language: str) -> list[NerSpan]:
        return []
