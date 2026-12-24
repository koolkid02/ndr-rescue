"""Score intent routing on the 300 sample conversations, with and without the model.

    uv run python -m evals.intent_eval                      # rules only (no key needed)
    LLM_PROVIDER=gemini uv run --env-file <env> python -m evals.intent_eval   # with the model  # noqa: E501

For each conversation with customer turns it takes the FIRST customer message, passes it through the guard,
and asks: which intent did the pipeline route it to? Gold comes from the file's action. The model is only
asked where the rules found nothing, the text is cleared, and no address is involved, exactly as in the
live conversation. Reports accuracy by language, latency, tokens and cost. No customer text is written out.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from app.agent.resolve.resolver import resolve
from app.agent.routing import address_claim, route
from app.config import Settings
from app.llm.context import case_for_model
from app.llm.gemini import PROMPT_VERSION
from app.llm.intent import IntentRequest
from app.main import build_classifier
from app.privacy.masker import TurnResult, mask_turn
from app.privacy.model_gate import Purpose, address_detected, customer_text_for_model
from app.privacy.places import has_possible_name
from evals.history import append_run

SAMPLES = Path(__file__).resolve().parents[1] / "tests" / "data_provided" / "sample_conversations.jsonl"
GOLD = {"reattempt": "reschedule", "address_update": "address", "prepaid": "payment", "rto": "refusal",
        "opt_out": "opt_out", "close_politely": "abuse", "redirect": "off_topic", "no_promise": "other"}  # fmt: skip  # noqa: E501
GROUP = {
    "never_ordered": "refusal",
    "address_wrong": "address",
}  # the model's finer label counts as a refusal here
TODAY = date(2026, 12, 21)  # a Monday: "kal" and "parso" are never a Sunday


def rules_intent(text: str, reason: str) -> tuple[str, TurnResult, bool]:
    """(intent from the rules alone, the guard's cleared text, whether an address was seen)."""
    guard = mask_turn([text], None)
    f = resolve(text, TODAY).safe
    date_reason = next(d.outcome for d in resolve(text, TODAY).decisions if d.field == "date")
    if f.opt_out == "opt_out":
        return "opt_out", guard, address_detected(guard.decisions)
    if address_claim(f):
        return "address", guard, address_detected(guard.decisions)
    seen = address_detected(guard.decisions)
    r = route(f, reason_code=reason, stage="asking", date_reason=date_reason)
    if r.claim == "reschedule":
        return "reschedule", guard, seen
    if f.claim_hint != "none":  # a return, "never ordered" or abuse: the rules decide it with no model
        return GROUP.get(f.claim_hint, f.claim_hint), guard, seen
    if f.payment != "none":
        return "payment", guard, seen
    return "other", guard, seen


def main() -> int:
    if not SAMPLES.exists():
        print("sample_conversations.jsonl is not in tests/data_provided (it is gitignored pilot data)")
        return 1
    clf = build_classifier(Settings.from_env())
    rows = [json.loads(line) for line in SAMPLES.open()]
    rows = [r for r in rows if r["customer_turns"]]
    hit: dict[str, dict[str, Counter[str]]] = {"rules": defaultdict(Counter), "model": defaultdict(Counter)}
    lat_rules: list[float] = []
    lat_model: list[float] = []
    lat_ok: list[float] = []  # answered calls only: this is what a live timeout should be set from
    lat_fail: list[float] = []
    calls: Counter[str] = Counter()
    errors: Counter[str] = Counter()  # "error http=429 RESOURCE_EXHAUSTED": counts only, never message text
    retries = 0
    tokens_in = tokens_out = 0
    cost = 0.0
    wrong: list[tuple[str, str, str, str]] = []
    for r in rows:
        lang, gold = r["language"], GOLD.get(r["gold"]["action"], "other")
        t0 = time.perf_counter()
        pred, guard, addr = rules_intent(r["customer_turns"][0], r["reason_code"])
        lat_rules.append((time.perf_counter() - t0) * 1000)
        hit["rules"][lang]["n"] += 1
        hit["rules"][lang]["ok"] += pred == gold
        final = pred
        if clf is not None:
            if pred == "other":
                text = customer_text_for_model(
                    Purpose.GENERAL,
                    guard.messages[0].text,
                    reason_code=r["reason_code"],
                    address_detected=addr,
                    uncertain=has_possible_name(str(guard.messages[0].text)),
                )
                if text is None:
                    calls["skipped_address_or_unknown_reason_or_uncertain"] += 1
                else:
                    case = case_for_model(  # the first message of a case: no history, nothing agreed yet
                        reason_code=r["reason_code"], stage="asking", last_key=None, partial_day=None,
                        partial_slot=None, booked=None, language=r["language"], turns=[], today=TODAY,
                    )  # fmt: skip
                    request = IntentRequest(
                        text, guard.messages[0].language, "asking", r["reason_code"], case
                    )
                    res = clf.classify(request)
                    for _ in range(2):  # a rate-limit answer says how long to wait: honour it, twice at most
                        if res.http_status != 429:
                            break
                        retries += 1
                        time.sleep(min(res.retry_after or 15.0, 60.0))
                        res = clf.classify(request)
                    calls[res.status] += 1
                    if res.status not in ("ok", "low_confidence"):
                        errors[f"{res.status} http={res.http_status or '-'} {res.detail or '-'}"] += 1
                    if res.status not in ("circuit_open", "skipped"):  # only real calls have a latency
                        (lat_ok if res.status == "ok" else lat_fail).append(res.latency_ms)
                        lat_model.append(res.latency_ms)
                    time.sleep(
                        float(os.environ.get("EVAL_PACE_SECONDS", "0"))
                    )  # stay under a free-tier limit
                    tokens_in, tokens_out, cost = (
                        tokens_in + res.input_tokens,
                        tokens_out + res.output_tokens,
                        cost + res.cost_paise,
                    )
                    if res.intent:
                        final = GROUP.get(res.intent, res.intent)
            else:
                calls["skipped_rules_decided"] += 1
            hit["model"][lang]["n"] += 1
            hit["model"][lang]["ok"] += final == gold
        if final != gold:
            wrong.append((r["conversation_id"], lang, gold, final))

    def table(kind: str) -> dict[str, float]:
        out = {lang: round(100 * c["ok"] / c["n"], 1) for lang, c in sorted(hit[kind].items())}
        n = sum(c["n"] for c in hit[kind].values())
        out["ALL"] = round(100 * sum(c["ok"] for c in hit[kind].values()) / max(n, 1), 1)
        return out

    def pct(xs: list[float], q: float) -> float:
        return round(sorted(xs)[min(len(xs) - 1, int(q * len(xs)))], 1) if xs else 0.0

    report = {
        "conversations_scored": len(rows),
        "accuracy_pct_rules_only": table("rules"),
        "latency_ms_rules": {"p50": pct(lat_rules, 0.5), "p95": pct(lat_rules, 0.95)},
    }
    if clf is not None:
        report |= {
            "accuracy_pct_rules_plus_model": table("model"),
            "model_calls": dict(calls),
            "failures_by_http_status_and_type": dict(errors.most_common()),
            "rate_limit_retries": retries,
            "latency_ms_answered": {
                "n": len(lat_ok),
                "p50": pct(lat_ok, 0.5),
                "p90": pct(lat_ok, 0.9),
                "p95": pct(lat_ok, 0.95),
                "max": max(lat_ok, default=0),
            },  # noqa: E501
            "latency_ms_failed": {"n": len(lat_fail), "p50": pct(lat_fail, 0.5), "p95": pct(lat_fail, 0.95)},
            "latency_ms_model": {
                "p50": pct(lat_model, 0.5),
                "p95": pct(lat_model, 0.95),
                "mean": round(statistics.fmean(lat_model), 1) if lat_model else 0,
            },
            "tokens": {"input": tokens_in, "output": tokens_out},
            "cost_paise_total": round(cost, 2),
            "cost_paise_per_call": round(
                cost / max(sum(calls[k] for k in calls if not k.startswith("skipped")), 1), 4
            ),
        }
    else:
        report["note"] = "no model configured (LLM_PROVIDER is none): rules-only baseline"
    report["first_wrong"] = [list(w) for w in wrong[:25]]  # ids and labels only, never text
    print(json.dumps(report, indent=1))
    settings = Settings.from_env()
    append_run(  # totals only: see evals/history.py
        "samples", len(rows), table("rules"), table("model") if clf is not None else None,
        model=settings.llm_model, prompt_version=PROMPT_VERSION,
    )  # fmt: skip
    out = Path(__file__).parent / "results"
    out.mkdir(exist_ok=True)
    (out / "intent_eval.json").write_text(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
