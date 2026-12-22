"""scripts/live_check.py against the in-process app and the fake TMS: each flow passes, no key shown."""

from __future__ import annotations

import importlib.util
import io
import sys
from contextlib import redirect_stdout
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

    def _call(
        self, url: str, body: dict[str, Any] | None = None, headers: dict[str, str] | None = None
    ) -> Any:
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
