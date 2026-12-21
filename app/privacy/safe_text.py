"""SafeText: text the guard has cleared. The only text a model call accepts.

Only app.privacy code may create one. Calling SafeText(...) directly raises, and
tests/unit/test_type_gate.py fails if any code outside app/privacy touches _issue.
"""

from __future__ import annotations


class GuardBlocked(Exception):
    """The guard refused to clear the text. Carries a rule id, never the text."""

    def __init__(self, rule_id: str) -> None:
        super().__init__(rule_id)
        self.rule_id = rule_id


class _Token:
    __slots__ = ()


_TOKEN = _Token()


class SafeText(str):
    __slots__ = ()

    def __new__(cls, text: str, *, _token: _Token | None = None) -> SafeText:
        if _token is not _TOKEN:
            raise TypeError("SafeText can only be created by the privacy guard")
        return super().__new__(cls, text)

    def __reduce__(self) -> tuple[object, tuple[str]]:
        # copy and pickle go through the same door as the guard
        return (_issue, (str(self),))


def _issue(text: str) -> SafeText:
    return SafeText(text, _token=_TOKEN)
