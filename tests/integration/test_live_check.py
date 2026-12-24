"""scripts/live_check.py against the in-process app and the fake TMS: each flow passes, no key shown."""

from __future__ import annotations

import importlib.util
import io
import sys
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from app.tms.models import Request
from tests.conftest import KEY
from tests.integration.helpers import Env

SPEC = importlib.util.spec_from_file_location(
    "live_check", Path(__file__).resolve().parents[2] / "scripts" / "live_check.py"
)
assert SPEC and SPEC.loader
live = importlib.util.module_from_spec(SPEC)
sys.modules["live_check"] = live
SPEC.loader.exec_module(live)

FLOWS = {"reschedule": "A1", "address": "A2", "return": "A3", "prepaid": "A4", "stop": "A5"}


class Local(live.Run):  # type: ignore[name-defined, misc]
    """The same script logic, with the network replaced by the in-process app and fake TMS."""

    def __init__(self, env: Env, pincode: str = "560038") -> None:
        super().__init__("http://app", "http://tms", KEY, pincode)
        self.env = env
        self.now = lambda: datetime(2026, 12, 21, 11, 30, tzinfo=live.IST)  # the app's fake Monday

    def _call(
        self, url: str, body: dict[str, Any] | None = None, headers: dict[str, str] | None = None
    ) -> Any:
        if url.endswith("/health"):
            return self.env.http.get("/health").json()
        if url.startswith("http://app"):
            r = self.env.http.post(url.removeprefix("http://app"), json=body)
            if r.status_code != 200:
                raise live.Failure(f"HTTP {r.status_code}")
            return r.json()
        if url.endswith("/health"):
            return self.env.http.get("/health").json()
        path = url.removeprefix("http://tms")
        resp = self.env.fake(Request("GET", path, {"Authorization": f"Bearer {KEY}"}))
        return resp.json


def world() -> Env:
    e = Env(lang="en")
    for awb in FLOWS.values():
        if awb not in e.fake.shipments:
            e.fake.add_shipment(awb)
        e.fake.add_ndr(awb, f"N-{awb}", reason_code="CUSTOMER_NOT_REACHABLE")
        e.fake.ndrs[-1]["customer"]["preferred_language"] = "en"
    return e


@pytest.mark.parametrize("flow", list(FLOWS))
def test_each_flow_passes_against_the_app_and_the_fake_tms(flow: str) -> None:
    run = Local(world())
    method = {"return": run.rto}.get(flow) or getattr(run, flow)
    assert method(FLOWS[flow])  # a detail line, no exception


def test_a_broken_flow_fails_instead_of_passing() -> None:
    e = world()
    run = Local(e)
    run.say = lambda cid, text: ["ok"]  # type: ignore[method-assign]  # the agent says nothing that books
    with pytest.raises(live.Failure):
        run.reschedule("A1")  # nothing was booked, so the check against the TMS must say so


def test_the_key_is_never_printed_and_a_missing_key_is_a_usage_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TMS_API_KEY", raising=False)
    assert live.main(["http://x", "--stop", "A5"]) == 2
    monkeypatch.setenv("TMS_API_KEY", KEY)
    assert live.main(["http://x"]) == 2  # no flow named

    def not_awake(self: Any, *a: Any, **k: Any) -> float:
        raise live.Failure(f"/health did not answer ok within 90 s ({KEY})")

    monkeypatch.setattr(live.Run, "wake", not_awake)  # do not really wait 90 s
    out = io.StringIO()
    with redirect_stdout(out):
        code = live.main(["http://127.0.0.1:9", "--stop", "A5"])
    assert code == 1 and KEY not in out.getvalue() and "FAIL" in out.getvalue()


def test_it_waits_for_a_sleeping_app_and_gives_up_after_90_seconds() -> None:
    now = [0.0]
    answers = iter([live.Failure("down")] * 4 + [{"status": "ok"}])

    class Sleepy(Local):
        def _call(self, url: str, body: Any = None, headers: Any = None) -> Any:
            a = next(answers)
            if isinstance(a, Exception):
                raise a
            return a

    def sleep(s: float) -> None:
        now[0] += s

    assert Sleepy(world()).wake(sleep=sleep, clock=lambda: now[0]) == 12.0  # four tries 3 s apart, then ok

    class Dead(Local):
        def _call(self, url: str, body: Any = None, headers: Any = None) -> Any:
            raise live.Failure("down")

    now[0] = 0.0
    with pytest.raises(live.Failure, match="90 s"):
        Dead(world()).wake(sleep=sleep, clock=lambda: now[0])
    assert 90 <= now[0] < 96


class Flaky(Local):
    """TMS reads fail with the given codes first (code, Retry-After seconds), then work."""

    def __init__(self, env: Env, failures: list[tuple[int, float]]) -> None:
        super().__init__(env)
        self.failures, self.waits = list(failures), []
        self.sleep = self.waits.append

    def _call(self, url: str, body: Any = None, headers: Any = None) -> Any:
        if url.startswith("http://tms") and self.failures:
            code, after = self.failures.pop(0)
            raise live.HttpFailure(f"HTTP {code}", code, after)
        return super()._call(url, body, headers)


def test_a_tms_read_is_retried_on_5xx_and_429_and_honours_retry_after() -> None:
    run = Flaky(world(), [(503, 0.0), (429, 7.0), (500, 0.0)])
    assert run.shipment("A1")["awb"] == "A1"
    assert run.waits == [1.0, 7.0, 4.0]  # backoff 1 s, Retry-After 7 s, backoff 4 s
    assert run.read_retries == 3


def test_retry_after_is_capped_and_parsed_as_seconds_or_a_date() -> None:
    assert live.retry_after_seconds("12") == 12.0 and live.retry_after_seconds(None) == 0.0
    assert live.retry_after_seconds("soon") == 0.0
    assert live.retry_after_seconds("Wed, 21 Oct 2026 07:28:30 GMT", now=1792567700.0) >= 0.0
    run = Flaky(world(), [(429, 9999.0)])
    run.shipment("A1")
    assert run.waits == [live.MAX_WAIT]


def test_a_persistent_5xx_fails_after_five_tries_and_says_it_was_the_sandbox() -> None:
    run = Flaky(world(), [(502, 0.0)] * 9)
    with pytest.raises(live.Failure, match="HTTP 502 after 5 tries"):
        run.shipment("A1")
    assert len(run.waits) == 4


def test_other_errors_are_not_retried() -> None:
    run = Flaky(world(), [(404, 0.0)])
    with pytest.raises(live.HttpFailure):
        run.shipment("A1")
    assert run.waits == []


def test_the_pincode_is_picked_by_asking_the_tms_first() -> None:
    e = world()
    run = Local(e, pincode="")
    e.fake.serviceable.clear()
    e.fake.serviceable.add("400013")  # the only one this TMS serves, and the 4th candidate
    assert run.pick_pincode() == "400013"
    assert run.address("A2")  # the address flow then uses it and passes
    assert e.fake.address("A2")["pincode"] == "400013"
    e.fake.serviceable.clear()
    with pytest.raises(live.Failure, match="no serviceable pincode"):
        run.pick_pincode()
    with pytest.raises(live.Failure, match="is not"):
        run.pick_pincode("999999")  # asked for, but the TMS does not serve it


def test_a_failed_flow_prints_what_the_bot_said_and_never_the_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class Quiet(Local):
        def _call(self, url: str, body: Any = None, headers: Any = None) -> Any:
            if body and "text" in body:  # the bot answers, but nothing is booked
                return {"messages": [{"text": f"Sorry, I did not understand. ({KEY})"}]}
            return super()._call(url, body, headers)

    e = world()
    monkeypatch.setattr(live, "Run", lambda *a, **k: Quiet(e))
    monkeypatch.setenv("TMS_API_KEY", KEY)
    code = live.main(["http://app", "--reschedule", "A1"])
    out = capsys.readouterr().out
    assert code == 1 and "FAIL  reschedule" in out and "did not understand" in out and "bot:" in out
    assert KEY not in out and "<key>" in out
