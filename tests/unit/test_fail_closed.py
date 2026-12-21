"""Fail closed: on error or doubt the text does not come out."""

from __future__ import annotations

import pytest

from app.privacy import masker
from app.privacy.masker import mask_turn
from app.privacy.ner import NerSpan
from app.privacy.safe_text import GuardBlocked

SECRET = "Call 9876543210 now"


class _Boom:
    def analyze(self, **_: object) -> list[object]:
        raise RuntimeError(SECRET)  # the message holds the text on purpose


class _Silent:
    def analyze(self, **_: object) -> list[object]:
        return []  # a detector that finds nothing: the self-check must still catch the phone


def test_detector_error_blocks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(masker, "_analyzer", lambda: _Boom())
    with pytest.raises(GuardBlocked) as exc:
        mask_turn([SECRET], None)
    assert exc.value.rule_id == "ERR-UNEXPECTED"
    assert "9876543210" not in str(exc.value) and exc.value.__cause__ is None


def test_self_check_catches_a_missed_phone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(masker, "_analyzer", lambda: _Silent())
    with pytest.raises(GuardBlocked) as exc:
        mask_turn([SECRET], None)
    assert exc.value.rule_id.startswith("SELF-DIGITS")


def test_self_check_catches_a_missed_customer_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(masker, "_analyzer", lambda: _Silent())
    with pytest.raises(GuardBlocked) as exc:
        mask_turn(["deliver to Kavya"], "Kavya Sharma")
    assert exc.value.rule_id == "SELF-NAME-01"


class _BrokenNer:
    def find_entities(self, text: str, language: str) -> list[NerSpan]:
        raise ValueError(text)


class _OddLabelNer:
    def find_entities(self, text: str, language: str) -> list[NerSpan]:
        return [NerSpan(0, 3, "ORGANISATION?", 0.9)]


def test_ner_error_blocks() -> None:
    with pytest.raises(GuardBlocked) as exc:
        mask_turn(["hello there"], None, ner=_BrokenNer())
    assert exc.value.rule_id == "ERR-UNEXPECTED"


def test_ner_label_we_cannot_place_blocks() -> None:
    with pytest.raises(GuardBlocked) as exc:
        mask_turn(["hello there"], None, ner=_OddLabelNer())
    assert exc.value.rule_id == "NER-UNKNOWN-LABEL"


def test_oversized_turn_blocks() -> None:
    with pytest.raises(GuardBlocked) as exc:
        mask_turn(["a" * (masker.MAX_TURN_CHARS + 1)], None)
    assert exc.value.rule_id == "LEN-01"


def test_non_string_blocks() -> None:
    with pytest.raises(GuardBlocked) as exc:
        mask_turn([b"bytes"], None)  # type: ignore[list-item]
    assert exc.value.rule_id == "ERR-TYPE-01"


def test_pluggable_ner_result_is_masked() -> None:
    class Ner:
        def find_entities(self, text: str, language: str) -> list[NerSpan]:
            i = text.index("Priya")
            return [NerSpan(i, i + 5, "PERSON", 0.9)]

    out = str(mask_turn(["Priya ne order kiya tha"], None, ner=Ner()).messages[0].text)
    assert out == "{name} ne order kiya tha"
