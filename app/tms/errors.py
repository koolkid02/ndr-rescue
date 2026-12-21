"""What can go wrong talking to the TMS, split by what the caller must do about it."""

from __future__ import annotations


class TmsError(Exception):
    """Base class. Messages never carry the API key or customer data."""


class TmsAuthError(TmsError):
    """401/403: the key is wrong. Retrying will not help."""


class TmsNotFound(TmsError):
    """404: no such shipment."""


class TmsRejected(TmsError):
    """4xx the TMS refused on purpose (bad date, bad slot). A definite no: the write did not happen."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(f"{status} {code}")
        self.status = status
        self.code = code


class TmsProtocolError(TmsError):
    """The response did not have the shape we verified against the sandbox."""


class TmsUnavailable(TmsError):
    """A read still failed after every retry."""


class TmsOutcomeUnknown(TmsError):
    """A write got no definite answer after every retry. It may or may not have been applied:
    the caller must reconcile (read the shipment) before telling anyone anything."""
