"""Run five flows through the two eval hooks of a live deployment, then check the TMS after each one.

    TMS_API_KEY=... uv run python scripts/live_check.py https://<service>.onrender.com \
        --reschedule AWB1 --address AWB2 --return AWB3 --prepaid AWB4 --stop AWB5 [--pincode 560001]

Each flow needs its own shipment with an open NDR in the sandbox (a flow changes the shipment, so a
shipment is used once). The key is read from the environment, sent only to the TMS and to the hook as
the hook requires, and never printed: every line of output is scrubbed of it. Replies can hold the
customer's address, so they are not printed; on a failure only a short, digit-masked start of the reply is.
Standard library only. Exit code 0 if every flow passes, 1 if any fails, 2 for a usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, NamedTuple

IST = timezone(timedelta(hours=5, minutes=30))
TIMEOUT = 40  # the first request after a free-plan sleep can take about a minute


class Failure(Exception):
    pass


class Result(NamedTuple):
    name: str
    ok: bool
    detail: str


class Run:
    def __init__(self, base: str, tms_base: str, key: str, pincode: str) -> None:
        self.base, self.tms_base, self.key, self.pincode = (
            base.rstrip("/"),
            tms_base.rstrip("/"),
            key,
            pincode,
        )

    # -------------------------------------------------------------- plumbing
    def scrub(self, text: str) -> str:
        return text.replace(self.key, "<key>")

    def _call(
        self, url: str, body: dict[str, Any] | None = None, headers: dict[str, str] | None = None
    ) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        h = {"Content-Type": "application/json", **(headers or {})}
        req = urllib.request.Request(url, data=data, headers=h, method="POST" if body is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # noqa: S310
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise Failure(f"HTTP {e.code} from {self.scrub(url.split('?')[0])}") from None
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            raise Failure(f"{type(e).__name__} calling {self.scrub(url.split('?')[0])}") from None

    def shipment(self, awb: str) -> dict[str, Any]:
        out = self._call(
            f"{self.tms_base}/v1/shipments/{awb}", headers={"Authorization": f"Bearer {self.key}"}
        )
        if not isinstance(out, dict):
            raise Failure("unexpected shipment shape")
        return out

    def start(self, awb: str) -> tuple[str, list[str]]:
        out = self._call(f"{self.base}/api/eval/conversations", {"awb": awb, "tms_api_key": self.key})
        texts = [m["text"] for m in out["messages"]]
        if not texts or not all(t.strip() for t in texts):
            raise Failure("the opening message was empty")
        return str(out["conversation_id"]), texts

    def say(self, cid: str, text: str) -> list[str]:
        out = self._call(f"{self.base}/api/eval/conversations/{cid}/messages", {"text": text})
        return [m["text"] for m in out["messages"]]

    def expect_reply(self, replies: list[str], what: str) -> None:
        if not any(r.strip() for r in replies):
            raise Failure(f"no reply after {what}")

    def wake(
        self, limit: float = 90.0, pause: float = 3.0, *, sleep: Any = time.sleep, clock: Any = time.monotonic
    ) -> float:
        """Call /health until it answers {"status": "ok"}, for up to `limit` seconds (a free-plan service
        sleeps when idle and takes about a minute to wake). Returns the seconds it took."""
        start = clock()
        while True:
            try:
                if self._call(f"{self.base}/health").get("status") == "ok":
                    return float(clock() - start)  # type: ignore[no-any-return]
            except Failure:
                pass
            if clock() - start >= limit:
                raise Failure(f"/health did not answer ok within {limit:.0f} s")
            sleep(pause)

    # -------------------------------------------------------------- the five flows
    def reschedule(self, awb: str) -> str:
        day = datetime.now(IST).date() + timedelta(days=1)
        if day.weekday() == 6:  # never a Sunday
            day += timedelta(days=1)
        before = self.shipment(awb)
        cid, _ = self.start(awb)
        self.expect_reply(self.say(cid, f"{day.strftime('%A')} evening"), "the day and slot")
        self.expect_reply(self.say(cid, "yes"), "the confirmation")
        after = self.shipment(awb)
        got = after.get("next_attempt") or {}
        if (got.get("date"), got.get("slot")) != (day.isoformat(), "evening"):
            raise Failure(f"next_attempt is {got.get('date')} {got.get('slot')}, expected {day} evening")
        grown = len(after.get("timeline", [])) - len(before.get("timeline", []))  # information only
        return f"next attempt {day} evening, timeline {grown:+d} entries"

    def address(self, awb: str) -> str:
        cid, _ = self.start(awb)
        self.expect_reply(self.say(cid, "my address is wrong"), "the address complaint")
        self.expect_reply(
            self.say(cid, f"Flat 12, Gandhi Nagar, near SBI ATM, Bengaluru, pincode {self.pincode}"),
            "the new address",
        )
        self.expect_reply(self.say(cid, "yes"), "the confirmation")
        pin = str((self.shipment(awb).get("address") or {}).get("pincode", ""))
        if pin != self.pincode:
            raise Failure("the shipment's pincode is not the one given")
        return "address pincode updated on the shipment"

    def rto(self, awb: str) -> str:
        cid, _ = self.start(awb)
        self.expect_reply(self.say(cid, "I don't want it, please return it"), "the return request")
        self.expect_reply(self.say(cid, "yes"), "the confirmation")
        status = str(self.shipment(awb).get("status", ""))
        if "RTO" not in status.upper():
            raise Failure(f"status is {status!r}, expected an RTO status")
        return f"status {status}"

    def prepaid(self, awb: str) -> str:
        cid, _ = self.start(awb)
        self.expect_reply(self.say(cid, "I have no cash, I will pay online"), "the payment request")
        self.expect_reply(self.say(cid, "yes"), "the confirmation")
        mode = str(self.shipment(awb).get("payment_mode", ""))
        if "prepaid" not in mode.lower():
            raise Failure(f"payment_mode is {mode!r}, expected prepaid")
        return f"payment_mode {mode}"

    def stop(self, awb: str) -> str:
        cid, _ = self.start(awb)
        self.say(cid, "STOP")  # may reply with a short goodbye or nothing
        if self.shipment(awb).get("opted_out") is not True:
            raise Failure("the shipment is not marked opted out")
        again = self.say(cid, "tomorrow evening")
        if any(t.strip() for t in again):
            raise Failure("the agent replied after STOP")
        return "opted out on the TMS, no reply afterwards"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("url", help="the live service, e.g. https://ndr-rescue.onrender.com")
    for flow in ("reschedule", "address", "return", "prepaid", "stop"):
        ap.add_argument(f"--{flow}", metavar="AWB", help=f"a shipment with an open NDR for the {flow} flow")
    ap.add_argument("--pincode", default="560001", help="a serviceable pincode for the address flow")
    args = ap.parse_args(argv)
    key = os.environ.get("TMS_API_KEY", "")
    if not key:
        print("TMS_API_KEY is not set in the environment", file=sys.stderr)
        return 2
    flows = {n: getattr(args, n) for n in ("reschedule", "address", "return", "prepaid", "stop")}
    chosen = {n: a for n, a in flows.items() if a}
    if not chosen:
        print("give at least one flow with its AWB, e.g. --reschedule DLV123", file=sys.stderr)
        return 2
    run = Run(
        args.url, os.environ.get("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net"), key, args.pincode
    )
    methods = {
        "reschedule": run.reschedule,
        "address": run.address,
        "return": run.rto,
        "prepaid": run.prepaid,
        "stop": run.stop,
    }  # noqa: E501
    results: list[Result] = []
    try:
        print(f"app awake after {run.wake():.0f} s")
    except Failure as e:
        print(f"FAIL  health      {run.scrub(str(e))}")
        return 1
    for name, awb in chosen.items():
        try:
            results.append(Result(name, True, methods[name](awb)))
        except Failure as e:
            results.append(Result(name, False, run.scrub(str(e))[:200]))
        except Exception as e:  # a bug in this script must not print a key or a reply
            results.append(Result(name, False, f"script error: {type(e).__name__}"))
    for r in results:
        print(f"{'PASS' if r.ok else 'FAIL'}  {r.name:<11} {r.detail}")
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
