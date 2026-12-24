"""Score the 60 held-out messages (evals/heldout_messages.jsonl), with and without the model.

    uv run --env-file .env python -m evals.heldout_eval

Fifteen messages per language (English, Hinglish, Hindi, Tamil), written after the rules were frozen and
worded differently from the 300 samples. They are NOT used to tune anything: run this to report a score, and
report it next to the sample score (`python -m evals.intent_eval`). The path through the pipeline is the same
as in the sample eval: the rules first, then the model only where the rules find nothing, the text is cleared,
and no address or possible name is involved. Gold is the intent label written beside each message.
"""

from __future__ import annotations

import json
import time
from collections import Counter, defaultdict
from pathlib import Path

from app.config import Settings
from app.llm.context import case_for_model
from app.llm.gemini import PROMPT_VERSION
from app.llm.intent import IntentRequest
from app.main import build_classifier
from app.privacy.model_gate import Purpose, customer_text_for_model
from app.privacy.places import has_possible_name
from evals.history import append_run
from evals.intent_eval import GROUP, TODAY, rules_intent

HELD = Path(__file__).with_name("heldout_messages.jsonl")


def main() -> int:
    clf = build_classifier(Settings.from_env())
    every = [json.loads(line) for line in HELD.open(encoding="utf-8")]
    rows = [
        r for r in every if r.get("held_out", True)
    ]  # a message the rules were then fixed for is not held out
    tuned_on = [r["id"] for r in every if not r.get("held_out", True)]
    acc: dict[str, dict[str, Counter[str]]] = {"rules": defaultdict(Counter), "model": defaultdict(Counter)}
    calls: Counter[str] = Counter()
    wrong: list[tuple[str, str, str, str, str]] = []
    for r in rows:
        lang, gold = r["language"], r["gold"]
        pred, guard, addr = rules_intent(r["text"], r["reason_code"])
        acc["rules"][lang]["n"] += 1
        acc["rules"][lang]["ok"] += pred == gold
        final, how = pred, "rules"
        if clf is not None:
            if pred != "other":
                calls["skipped_rules_decided"] += 1
            else:
                text = customer_text_for_model(
                    Purpose.GENERAL, guard.messages[0].text, reason_code=r["reason_code"],
                    address_detected=addr, uncertain=has_possible_name(str(guard.messages[0].text)),
                )  # fmt: skip
                if text is None:
                    calls["skipped_address_or_uncertain"] += 1
                else:
                    case = case_for_model(
                        reason_code=r["reason_code"], stage="asking", last_key=None, partial_day=None,
                        partial_slot=None, booked=None, language=lang, turns=[], today=TODAY,
                    )  # fmt: skip
                    res = clf.classify(
                        IntentRequest(text, guard.messages[0].language, "asking", r["reason_code"], case)
                    )
                    if res.http_status == 429:  # free tier: wait once and try again
                        time.sleep(min(res.retry_after or 15.0, 60.0))
                        res = clf.classify(
                            IntentRequest(text, guard.messages[0].language, "asking", r["reason_code"], case)
                        )
                    calls[res.status] += 1
                    if res.intent:
                        final, how = GROUP.get(res.intent, res.intent), "model"
            acc["model"][lang]["n"] += 1
            acc["model"][lang]["ok"] += final == gold
        if final != gold:
            wrong.append((r["id"], lang, gold, final, how))

    def table(kind: str) -> dict[str, float]:
        out = {k: round(100 * c["ok"] / c["n"], 1) for k, c in sorted(acc[kind].items())}
        n = sum(c["n"] for c in acc[kind].values())
        out["ALL"] = round(100 * sum(c["ok"] for c in acc[kind].values()) / max(n, 1), 1)
        return out

    report: dict[str, object] = {
        "messages": len(rows),
        "no_longer_held_out": tuned_on,
        "accuracy_pct_rules_only": table("rules"),
    }
    if clf is None:
        report["note"] = "no model configured (LLM_PROVIDER is none): rules-only"
    else:
        report["accuracy_pct_rules_plus_model"] = table("model")
        report["model_calls"] = dict(calls)
    report["wrong"] = wrong
    print(json.dumps(report, indent=1, ensure_ascii=False))
    append_run(  # totals only: see evals/history.py
        "heldout", len(rows), table("rules"), table("model") if clf is not None else None,
        model=Settings.from_env().llm_model, prompt_version=PROMPT_VERSION,
    )  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
