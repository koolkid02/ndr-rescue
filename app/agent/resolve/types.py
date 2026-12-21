"""Shared result types for entity resolution. Ambiguous or missing means "unknown", never a guess."""

from __future__ import annotations

from typing import Final, Literal

UNKNOWN: Final = "unknown"
Unknown = Literal["unknown"]

Slot = Literal["morning", "afternoon", "evening"]
OptOut = Literal["opt_out", "none", "unknown"]
Confirmation = Literal["yes", "no", "unknown"]
