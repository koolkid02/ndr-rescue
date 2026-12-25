"""Shared harness for the hook tests: a real app wired to the fault-injecting fake TMS."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.conftest import KEY, MON, ist_morning
from tests.fake_tms import FakeClock, FakeTms

AWB, NDR = "DLVHOOK0001", "NDRHOOK0001"


class Env:
    def __init__(
        self,
        *,
        lang: str | None = "hinglish",
        reason: str = "CUSTOMER_NOT_REACHABLE",
        enabled: bool = True,
        recover_every: float = 0,
        classifier: object = None,
        console_token: str = "",
        free_replies: bool = False,
        settings_extra: dict[str, Any] | None = None,
        whatsapp_sender: object = None,
        call_placer: object = None,
    ):
        self.clock = FakeClock()
        self.fake = FakeTms(today=MON, clock=self.clock, api_key=KEY)
        self.fake.add_shipment(AWB)
        self.fake.add_ndr(AWB, NDR, reason_code=reason)
        self.fake.ndrs[0]["customer"]["preferred_language"] = lang
        self.today = [MON]
        self.at: datetime | None = None  # a fixed instant overrides the default 11:30 IST
        settings = Settings(
            eval_hooks_enabled=enabled,
            phone_hash_key="test-hash-key",
            recover_interval_seconds=recover_every,
            console_token=console_token,
            free_replies=free_replies,
            **(settings_extra or {}),
        )
        self.app = create_app(
            settings,
            transport_factory=lambda: self.fake,
            clock=lambda: self.at or ist_morning(self.today[0]),
            sleep=self.clock.sleep,
            monotonic=self.clock.now,  # the rate limiter runs on the fake clock: a wait costs no real time
            classifier=classifier,  # type: ignore[arg-type]
            whatsapp_sender=whatsapp_sender,  # type: ignore[arg-type]
            call_placer=call_placer,  # type: ignore[arg-type]
        )
        self.http = TestClient(self.app)

    def start(self, awb: str = AWB, key: str = KEY) -> dict[str, Any]:
        r = self.http.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": key})
        assert r.status_code == 200, r.text
        return r.json()  # type: ignore[no-any-return]

    def say(self, cid: str, text: str) -> list[str]:
        r = self.http.post(f"/api/eval/conversations/{cid}/messages", json={"text": text})
        assert r.status_code == 200, r.text
        return [m["text"] for m in r.json()["messages"]]


def ist(day: Any, hour: int, minute: int = 0) -> datetime:
    """The UTC instant for `hour:minute` IST on `day`."""
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=UTC) - timedelta(hours=5, minutes=30)
