"""The only door to a model accepts SafeText, nothing else.

No model is wired in yet. This module exists so the type gate is in place before one is.
"""

from __future__ import annotations

from app.privacy.safe_text import SafeText


def require_safe(text: object) -> SafeText:
    """Runtime half of the gate. mypy enforces the static half through the signature."""
    if type(text) is not SafeText:
        raise TypeError("model input must be SafeText issued by the privacy guard")
    return text


def complete(prompt: SafeText) -> str:
    require_safe(prompt)
    raise NotImplementedError("no model is connected yet")
