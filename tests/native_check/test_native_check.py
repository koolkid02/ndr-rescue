"""Telugu and Kannada have no sample chats, so these cases are ours.

Written without a native speaker. They pass today, but the cue words and the phrasing need a
native speaker's review before anyone relies on them. Run only these with:
    uv run pytest -m native_check
"""

from __future__ import annotations

import pytest

from app.privacy.masker import mask_turn
from tests.fixtures.pii_cases import CUSTOMER, NATIVE_CHECK, Case

pytestmark = pytest.mark.native_check


@pytest.mark.parametrize("case", NATIVE_CHECK, ids=lambda c: c.id)
def test_telugu_and_kannada_pii_is_masked(case: Case) -> None:
    result = mask_turn([case.text], CUSTOMER)
    out = str(result.messages[0].text)
    for secret in case.secrets:
        assert secret not in out, f"{case.id}: {secret!r} survived: {out!r}"
    for placeholder in case.placeholders:
        assert placeholder in out, f"{case.id}: {placeholder} missing: {out!r}"
    assert result.messages[0].language == case.lang
