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
from email.utils import parsedate_to_datetime
from typing import Any, NamedTuple

IST = timezone(timedelta(hours=5, minutes=30))
TIMEOUT = 40  # the first request after a free-plan sleep can take about a minute


READ_ATTEMPTS = 5  # a TMS read is tried this many times on a 5xx or 429
MAX_WAIT = 60.0  # never wait longer than this for one retry, whatever Retry-After says


class Failure(Exception):
    pass


class HttpFailure(Failure):
    """An HTTP error answer: the code, and the seconds the server asked us to wait (Retry-After)."""

    def __init__(self, message: str, code: int, retry_after: float = 0.0) -> None:
        super().__init__(message)
        self.code, self.retry_after = code, retry_after


def retry_after_seconds(value: str | None, now: float | None = None) -> float:
    """Retry-After as seconds: a number, or an HTTP date. Anything else is 0 (no hint)."""
    if not value:
        return 0.0
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value).timestamp()
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, when - (time.time() if now is None else now))


class Result(NamedTuple):
    name: str
    ok: bool
    detail: str


CANDIDATE_PINCODES = (
    "560001",
    "560038",
    "400001",
    "400013",
    "110001",
    "600001",
    "700001",
    "500001",
    "411001",
)


class Run:
    def __init__(self, base: str, tms_base: str, key: str, pincode: str) -> None:
        self.base, self.tms_base, self.key, self.pincode = (
            base.rstrip("/"),
            tms_base.rstrip("/"),
            key,
            pincode,
        )
        self.sleep: Any = time.sleep
        self.now: Any = lambda: datetime.now(IST)  # the clock the reschedule flow picks its day from
        self.chat: list[tuple[str, str]] = []  # this flow's messages, to show what the bot said if it fails
        self.read_retries = 0  # how many times a TMS read had to be tried again (shown in the output)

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
            raise HttpFailure(
                f"HTTP {e.code} from {self.scrub(url.split('?')[0])}",
                e.code,
                retry_after_seconds(e.headers.get("Retry-After") if e.headers else None),
            ) from None
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            raise Failure(f"{type(e).__name__} calling {self.scrub(url.split('?')[0])}") from None

    def _read(self, url: str, headers: dict[str, str]) -> Any:
        """A TMS read, tried again on a 5xx or 429 so a sandbox hiccup does not look like a bot failure.
        It waits for Retry-After (at most MAX_WAIT), else 1, 2, 4, 8 s. Other errors are not retried."""
        for attempt in range(1, READ_ATTEMPTS + 1):
            try:
                return self._call(url, headers=headers)
            except HttpFailure as e:
                if not (e.code == 429 or 500 <= e.code < 600):
                    raise
                if attempt == READ_ATTEMPTS:
                    raise Failure(
                        f"TMS read failed: HTTP {e.code} after {attempt} tries (the sandbox, not the bot)"
                    ) from None
                self.read_retries += 1
                self.sleep(min(e.retry_after or min(2.0 ** (attempt - 1), 8.0), MAX_WAIT))
        raise AssertionError("unreachable")  # pragma: no cover

    def shipment(self, awb: str) -> dict[str, Any]:
        out = self._read(f"{self.tms_base}/v1/shipments/{awb}", {"Authorization": f"Bearer {self.key}"})
        if not isinstance(out, dict):
            raise Failure("unexpected shipment shape")
        return out

    def start(self, awb: str) -> tuple[str, list[str]]:
        out = self._call(f"{self.base}/api/eval/conversations", {"awb": awb, "tms_api_key": self.key})
        texts = [m["text"] for m in out["messages"]]
        self.chat = [("bot", t) for t in texts]
        if not texts or not all(t.strip() for t in texts):
            raise Failure("the opening message was empty")
        return str(out["conversation_id"]), texts

    def say(self, cid: str, text: str) -> list[str]:
        self.chat.append(("you", text))
        out = self._call(f"{self.base}/api/eval/conversations/{cid}/messages", {"text": text})
        replies = [m["text"] for m in out["messages"]]
        self.chat += [("bot", t) for t in replies]
        return replies

    def pick_pincode(self, wanted: str | None = None) -> str:
        """A pincode the TMS says is valid and serviceable: the one asked for, or the first candidate."""
        for pin in [wanted] if wanted else CANDIDATE_PINCODES:
            try:
                body = self._read(
                    f"{self.tms_base}/v1/pincodes/{pin}", {"Authorization": f"Bearer {self.key}"}
                )
            except Failure:
                continue
            if isinstance(body, dict) and body.get("valid") and body.get("serviceable"):
                return str(pin)
        raise Failure(f"no serviceable pincode found{' (' + wanted + ' is not)' if wanted else ''}")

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
                    return float(clock() - start)
            except Failure:
                pass
            if clock() - start >= limit:
                raise Failure(f"/health did not answer ok within {limit:.0f} s")
            sleep(pause)

    # -------------------------------------------------------------- the five flows
    def reschedule(self, awb: str) -> str:
        day = self.now().date() + timedelta(days=1)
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
        self.pincode = self.pick_pincode(self.pincode or None)  # asked of the TMS first: never a guess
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
    ap.add_argument(
        "--pincode", default="", help="a pincode for the address flow (default: one the TMS accepts)"
    )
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
    transcripts: dict[str, list[tuple[str, str]]] = {}
    for name, awb in chosen.items():
        run.chat = []
        try:
            results.append(Result(name, True, methods[name](awb)))
        except Failure as e:
            results.append(Result(name, False, run.scrub(str(e))[:200]))
            transcripts[name] = list(run.chat)
        except Exception as e:  # a bug in this script must not print the key
            results.append(Result(name, False, f"script error: {type(e).__name__}"))
            transcripts[name] = list(run.chat)
    for r in results:
        print(f"{'PASS' if r.ok else 'FAIL'}  {r.name:<11} {r.detail}")
        for who, text in transcripts.get(r.name, [])[-10:]:  # what the bot said, so a failure can be read
            print(f"      {who:>3}: {run.scrub(text)[:300]!r}")
    if run.read_retries:
        print(f"note: {run.read_retries} TMS read(s) were retried after a 5xx or 429")
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
