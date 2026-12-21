"""Fakes for the interfaces the agent depends on."""

from __future__ import annotations

from app.agent.ports import PincodeStatus


class FakePincodeChecker:
    """Serviceable if listed. `down` simulates a TMS that cannot answer; `explode` an exception."""

    def __init__(self, serviceable: set[str], *, down: bool = False, explode: bool = False) -> None:
        self.serviceable = serviceable
        self.down = down
        self.explode = explode
        self.calls: list[str] = []

    def check(self, pincode: str) -> PincodeStatus:
        self.calls.append(pincode)
        if self.explode:
            raise TimeoutError("TMS timed out")
        if self.down:
            return PincodeStatus.UNKNOWN
        return PincodeStatus.SERVICEABLE if pincode in self.serviceable else PincodeStatus.NOT_SERVICEABLE
