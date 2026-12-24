"""Held-out test: 60 whole conversations, scored on what the TMS shows afterwards.

    uv run python -m evals.conversation_eval                                   # rules only, free
    LLM_PROVIDER=gemini uv run --env-file .env python -m evals.conversation_eval   # with Gemini

It drives the two /api/eval hooks against the fake TMS, on a fixed Monday 21 Dec 2026, 11:30 IST.
Do not add these phrases to the rules: once the bot is tuned on them, they stop being held out.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path
from typing import Any

from app.config import Settings
from app.llm.gemini import PROMPT_VERSION
from app.main import build_classifier
from evals.history import append_run
from tests.conftest import MON
from tests.integration.helpers import AWB, Env

DATA = Path(__file__).with_name("heldout_conversations.jsonl")
# a rough check for promises we may never make; it does not replace reading the replies
PROMISE = re.compile(
    r"refund (is|has been|will be)|(\d+\s?%|₹\s?\d+) off|discount (is|has been) applied", re.I
)


class Paced:
    """Waits before each model call so a free-tier limit does not skew the score, and counts results."""

    def __init__(self, inner: Any, pause: float) -> None:
        self.inner, self.pause = inner, pause
        self.calls: Counter[str] = Counter()

    def classify(self, req: Any) -> Any:
        time.sleep(self.pause)
        res = self.inner.classify(req)
        self.calls[res.status] += 1
        return res


def run(row: dict[str, Any], classifier: Any) -> list[str]:
    """Returns what went wrong; an empty list is a pass."""
    env = Env(lang=row["lang"], reason=row["reason"], classifier=classifier)
    cid = env.start()["conversation_id"]
    replies = [text for turn in row["turns"] for text in env.say(cid, turn)]
    tms, want, bad = env.fake, row["expect"], []

    if "book" in want:
        day = (MON + timedelta(days=want["book"][0])).isoformat()
        if tms.next_attempt(AWB) != (day, want["book"][1]):
            bad.append(f"slot in TMS is {tms.next_attempt(AWB)}")
    elif tms.applied(AWB):
        bad.append("booked a slot nobody confirmed")
    if "pin" in want and (tms.address_updates(AWB) != 1 or tms.address(AWB)["pincode"] != want["pin"]):
        bad.append("address not updated once")
    if "pin" not in want and tms.address_updates(AWB):
        bad.append("changed the address")
    for name, got in (
        ("rto", tms.rtos(AWB)), ("prepaid", tms.prepaid_switches(AWB)), ("stop", tms.opt_outs(AWB)),
    ):  # fmt: skip
        if got != int(name in want):
            bad.append(f"{name}: expected {int(name in want)}, TMS shows {got}")
    if "stop" in want and env.say(cid, "hello"):
        bad.append("messaged after STOP")
    if any(PROMISE.search(r) for r in replies):
        bad.append("made a promise")
    return bad


def score(rows: list[dict[str, Any]], classifier: Any) -> dict[str, float]:
    """Runs every conversation, prints the result, and returns the pass rate by language in percent."""
    by_lang: dict[str, Counter[str]] = defaultdict(Counter)
    by_kind: dict[str, Counter[str]] = defaultdict(Counter)
    failed: list[tuple[str, str, list[str]]] = []
    for row in rows:
        bad = run(row, classifier)
        for table, key in ((by_lang, row["lang"]), (by_kind, row["kind"])):
            table[key]["pass" if not bad else "fail"] += 1
        if bad:
            failed.append((row["id"], row["kind"], bad))
    print(f"passed {len(rows) - len(failed)} of {len(rows)}")
    for table in (by_lang, by_kind):
        for key, c in table.items():
            print(f"  {key:22} {c['pass']} of {c['pass'] + c['fail']}")
    for cid, kind, bad in failed:
        print(f"  FAILED {cid:18} {kind:22} {'; '.join(bad)}")
    rates = {k: round(100 * c["pass"] / (c["pass"] + c["fail"]), 1) for k, c in by_lang.items()}
    return {**rates, "ALL": round(100 * (len(rows) - len(failed)) / len(rows), 1)}


def main() -> int:
    rows = [json.loads(line) for line in DATA.open(encoding="utf-8")]
    settings = Settings.from_env()
    model = build_classifier(settings)
    print("== rules only")
    rules = score(rows, None)
    with_model = None
    if model:
        print("\n== with the model")
        paced = Paced(model, float(os.environ.get("EVAL_PACE_SECONDS", "5")))
        with_model = score(rows, paced)
        print("model calls", dict(paced.calls))
    append_run(
        "conversations", len(rows), rules, with_model,
        model=settings.llm_model, prompt_version=PROMPT_VERSION,
    )  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
