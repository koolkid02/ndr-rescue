"""Telugu and Kannada for Step 2. Written without a native speaker: review before trusting.

Run only these with:  uv run pytest -m native_check
"""

from __future__ import annotations

from datetime import date

import pytest

from app.agent.resolve.dates import resolve_date
from app.agent.resolve.intent import detect_confirmation, detect_opt_out
from app.agent.resolve.slots import resolve_slot
from tests.fixtures.address_cases import NATIVE_CHECK, AddrCase
from tests.unit.test_address import _check

pytestmark = pytest.mark.native_check
MON = date(2026, 12, 21)


@pytest.mark.parametrize("case", NATIVE_CHECK, ids=lambda c: c.id)
def test_telugu_kannada_addresses(case: AddrCase) -> None:
    _check(case)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("రేపు సాయంత్రం రండి", date(2026, 12, 22)),  # Telugu: tomorrow evening
        ("ఎల్లుండి ఉదయం", date(2026, 12, 23)),  # day after tomorrow, morning
        ("ఈ రోజు", date(2026, 12, 21)),
        ("ನಾಳೆ ಸಂಜೆ ಬನ್ನಿ", date(2026, 12, 22)),  # Kannada: tomorrow evening
        ("ನಾಡಿದ್ದು ಬೆಳಿಗ್ಗೆ", date(2026, 12, 23)),
        ("ಇಂದು", date(2026, 12, 21)),
    ],
)
def test_telugu_kannada_dates(text: str, expected: date) -> None:
    assert resolve_date(text, MON).value == expected


@pytest.mark.parametrize(
    ("text", "slot"),
    [
        ("ఉదయం", "morning"), ("మధ్యాహ్నం", "afternoon"), ("సాయంత్రం", "evening"),
        ("ಬೆಳಿಗ್ಗೆ", "morning"), ("ಮಧ್ಯಾಹ್ನ", "afternoon"), ("ಸಂಜೆ", "evening"),
    ],
)  # fmt: skip
def test_telugu_kannada_slots(text: str, slot: str) -> None:
    assert resolve_slot(text).value == slot


def test_telugu_kannada_intents() -> None:
    assert detect_opt_out("మెసేజ్‌లు ఆపండి")[0] == "opt_out"
    assert detect_opt_out("ಸಂದೇಶ ಕಳುಹಿಸುವುದನ್ನು ನಿಲ್ಲಿಸಿ")[0] == "opt_out"
    assert detect_confirmation("అవును, సరే")[0] == "yes"
    assert detect_confirmation("ಹೌದು")[0] == "yes"
    assert detect_confirmation("తప్పు")[0] == "no"
    assert detect_confirmation("ತಪ್ಪು")[0] == "no"
