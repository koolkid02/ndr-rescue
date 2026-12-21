# LLM intent layer: plan (draft, not built)

Principle: **PII handling is deterministic; conversation may use an LLM.** The model interprets and
writes text; code checks the rules and performs every action (hard rule 6). Address update is built
first (done); this layer comes after.

## What the model does
1. **Classify** one customer message into a closed set: `opt_out, reschedule, address, payment,
   refusal, abuse, off_topic, confirm_yes, confirm_no, other`. This covers what the lexicons cannot:
   payment, refusal ("never ordered"), abuse, off-topic, and messy Tamil/Telugu/Kannada.
2. *Later:* write natural replies from the fixed situation. Out of scope for the first cut.

## Interface (app/llm)
`IntentClassifier.classify(IntentRequest) -> IntentResult`, with four implementations:
`RulesClassifier` (today's deterministic lexicon, always available, the fallback),
`HostedClassifier` (one provider adapter), `LocalClassifier` (Ollama), `FakeClassifier` (tests).
The request carries **SafeText** (via the model gate), language, stage, reason code, and which fields
are collected or missing: allowed fields only. The result is JSON `{intent, confidence}`, validated
against the enum; anything else is treated as a failure.

## How it combines with the rules (the safety asymmetry)
- Rules run first. They always win on: exact STOP and clear "don't message me", address cues, dates
  and slots. The model never overrides those.
- The model may only **escalate toward safety**: if rules say "none" and the model says `opt_out` with
  confidence at or above the threshold, the customer gets no further automatic message and the desk is
  flagged (a "soft stop"); a person confirms. It can never turn a rules `opt_out` into "no".
- For claims with no deterministic signal (payment, refusal, abuse, off-topic) the model's answer
  picks the tool, if confidence passes the threshold. Otherwise the NDR reason's default applies.
- **No customer text goes to the model** in an ADDRESS_ISSUE case or when an address was detected
  (CLAUDE.md). There routing stays fully deterministic.

## Failure behaviour
Short hard timeout (about 1.5 s, no retry on the hot path), a circuit breaker after N consecutive
failures, and on timeout, error, invalid JSON, low confidence or an exhausted free quota: fall back to
the rules, silently and logged. STOP never waits for the model: rules decide first and the model runs
only if they did not.

## Cost and latency logging
Every call writes one `llm_calls` row (table exists): model, input and output tokens, **cost in paise**,
latency, status, trace and case id. No text. Cost = tokens x configured price per million (free tier =
0, but tokens and quota used are still counted, with a warning at 80% of the daily limit). The
metric Dellivery asked for (cost per rescued shipment, target under INR 10) comes from this table.

## Privacy checks
Leak test: run the planted-PII corpus through the prompt builder and assert no value appears in any
prompt. Customer text is data inside delimiters; the model has no tools and its output is validated, so
an injected instruction can at worst produce a wrong enum value, which the rules then bound.

## Choosing a model (researched 2026-12-22; numbers are third-party summaries, verify before relying)
| Option | Free access | Fit |
|---|---|---|
| Groq-hosted small instruct model | free tier, no card; per-model limits (reports range from ~1,000 to 14,400 requests/day, conflicting) | fast; best first candidate; check its data terms |
| Local model via Ollama | free, no third party sees anything | no data exposure; Indic quality and latency unknown, must measure |
| Cloudflare Workers AI small Llama | 10,000 "neurons"/day free | very cheap to try; multilingual quality unclear |
| Gemini free tier | volatile (reports of 20 to 500 requests/day) | **not for customer text**: Google says free-tier content is used to improve products and may be human-reviewed |
| Cerebras | no standing free tier now; one-time ~$5 trial credit | not a free option |

Recommendation: build the interface, then evaluate **Groq small model vs local Ollama model** side by
side on our eval set and pick on measured accuracy per language, p95 latency (target under 1 s) and data
terms. A free tier is fine for development, evaluation and the demo; production needs a paid or
self-hosted option because free limits change and the fallback exists for the day a quota runs out.

## Evaluation
Per-language intent accuracy on the 300 sample conversations (fixed-hash holdout kept separate);
synthetic STOP / anger / abuse / off-topic / payment / refusal sets in all six languages (Telugu and
Kannada marked for a native speaker); agreement with the rules in shadow mode; leak test; latency and
cost report.

## Rollout
1. Shadow: the model runs, its answer is logged, nothing changes. 2. On for no-claim messages.
3. Escalate-only STOP assist. Each step behind its own flag; one kill switch.

## Decisions needed
Provider and model; soft stop (desk confirms) versus asking the customer to reply STOP; confidence
thresholds; the timeout; whether the model also writes replies.
