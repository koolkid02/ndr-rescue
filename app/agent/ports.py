"""Interfaces the agent depends on. Real implementations come later; tests use fakes."""

from __future__ import annotations

from enum import StrEnum
from typing import Protocol


class PincodeStatus(StrEnum):
    SERVICEABLE = "serviceable"
    NOT_SERVICEABLE = "not_serviceable"
    UNKNOWN = "unknown"  # the TMS could not answer: never treat that as a yes or a no


class PincodeChecker(Protocol):
    def check(self, pincode: str) -> PincodeStatus: ...
