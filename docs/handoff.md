# Handoff

NDR rescue pilot for Dellivery (India AI Open, Round 2). Deadline **27 Dec 2026**.
Repo: https://github.com/koolkid02/ndr-rescue (public). Rules: `docs/CLAUDE.md`. Choices and trade-offs:
[`docs/decisions.md`](decisions.md) (D1 to D30). Discovery note: [`docs/discovery.md`](discovery.md). Data model:
`docs/schema.dbml`. Model plan: `docs/llm-intent-plan.md`. How to run and what is live: the README.

State (25 Dec 2026): **2155 tests pass, 22 known failures (strict xfail), ruff and mypy are clean.** CI runs checks and
a Docker build with a `/health` check.

## How to run things
```bash
uv sync                                   # Python 3.12
uv run pytest                             # everything (about 20 s)
uv run pytest tests/unit/test_known_failures.py -rx   # what the guard knowingly misses
uv run ruff check . && uv run mypy        # lint and strict types
uv run --env-file .env uvicorn --factory app.main:app_factory   # the API (EVAL_HOOKS_ENABLED=true for the hooks)
```
Settings are environment variables; names are in `.env.example` (values never in git). **A guard blocks the
assistant from reading `.env`**, so anything that needs the keys is run by you with a `!` prefix.

**Evals** (the sample file `tests/data_provided/sample_conversations.jsonl` is gitignored pilot data):
```bash
uv run python -m evals.intent_eval          # 279 sample messages
uv run python -m evals.heldout_eval         # 59 held-out messages: never tune on these
uv run python -m evals.conversation_eval    # 60 held-out conversations: never tune on these
! LLM_PROVIDER=gemini uv run --env-file .env python -m evals.intent_eval     # adds the model (same for the others)
uv run python -m evals.sample_chats --model stub   # 20 sample chats (or --model gemini)
```
Each run appends a line to `evals/history.jsonl` (commit, date, prompt version, scores); the console's AI health tab
reads it. Output with details goes to `evals/results/` (gitignored). `scripts/live_check.py` checks a deployed service.

## Eval scores (Gemini gemini-3.5-flash-lite, prompt e982e341, 25 Dec 2026, at `4bcb21e`)
| Set | Rules only | With model |
|---|---|---|
| 279 samples | 93.5% | 96.4% |
| 59 held-out messages | 83.1% | 93.2% |
| 60 held-out conversations (final TMS state) | 85.0% | 98.3% (59 of 60) |

Weakest with the model: Hindi on the samples (93.2%) and Hinglish in the conversations (93.3%). The sets were written
separately from the samples, but we fixed some bugs they exposed, by cause, so later scores are slightly optimistic.

## What is built
- **Guard (`app/privacy`)**: local masking in six languages, fails closed; `SafeText` can only be made by the guard;
  the model gate sends no customer text in an ADDRESS_ISSUE case, when an address, name or place is uncertain, or
  for an unknown reason code. The known gaps are strict xfail tests.
- **Resolution (`app/agent/resolve`)**: dates in IST (today to +3, never Sunday), slots, clock times, STOP by intent,
  yes/no, payment, claims (refusal, never ordered, abuse, complaint, refund and discount asks), small talk, typed
  addresses.
- **Turn graph (`app/agent`)**: guard, resolve, classify, decide, act, reply. `decide()` is pure; the model only
  interprets and writes. Per-conversation locks. Reply policy FREE/MIXED/FIXED (`FREE_REPLIES` off by default).
- **TMS (`app/tms`)**: retries, `Retry-After`, 30/min per key, pagination, write-ahead idempotent writers
  (`tms_writes`), lost-response reconciliation, a background settle loop. Rescued needs a succeeded write.
- **LLM (`app/llm`)**: Gemini behind an interface; code-written case summary and history tags; only the newest masked
  message; timeout, confidence floor, breaker, rules fallback; every call logged with its prompt version.
- **Console (`app/console`)**: list, filters, masked conversation, timeline, takeover, desk replies (also delivered
  to a linked WhatsApp tester), close through the writers, KPIs, AI health, demo button; no desk reply to an
  opted-out customer.
- **Channels (`app/chat`)**: eval hooks; web chat page; Twilio WhatsApp sandbox adapter (signed webhook, background
  ack, MessageSid dedupe, one message per turn, 3 s gap, 429 wait and retry, D30).
- **Phone call (branch `call-step`, not merged)**: `app/chat/voice.py`, `voice_text.py`, `app/db/calls.py`, migration 0005. One call
  per case before the desk, or at once after a failed WhatsApp delivery. Off by default (`CALLS_ENABLED`, `CALLS_ALLOWED_NUMBERS`,
  `PUBLIC_BASE_URL`, `TWILIO_VOICE_FROM`). `scripts/call_test.py` is the line test. Not yet seen: Twilio's real signature
  (the tunnel test showed none), Hindi and Tamil voices, a whole call on the deployed service. D32.
- **Poller and reminders**: `app/poller.py` (off by default; needs `POLLER_ENABLED` and `TMS_API_KEY`), reminders
  after 30 minutes then the desk after 30 more, quiet hours 21:00 to 09:00 IST, polled and WhatsApp cases only.
- **Data**: SQLite migrations 0001 to 0004, matching `docs/schema.dbml`.
- **Deploy**: Dockerfile, `render.yaml`, CI. The free Render plan has no disk: the database is lost on restart,
  redeploy and idle spin-down (about 15 minutes), and the first request after that is slow.

## Known gaps
- No channel reaches a real customer's own number; the poller's openings wait in the chat thread or a linked tester.
- Hindi and Tamil wording needs a native speaker; Telugu and Kannada replies fall back to English.
- The slot cutoffs are UNCONFIRMED (D17). How the payment link reaches the customer is open.
- No per-brand config (G2), no cost-per-rescue report beyond the console estimate (G1), no runbook.
- Bad-pincode limit is two (our proposal). Raw-text retention is 30 days (our choice).
- TMS keys are memory-only by rule, so a restart loses the retry of unsettled writes; a deployment key (`TMS_API_KEY`)
  would fix it. After an RTO or an address change the desk takes over.
- Open from the brief: what the 31% RTO rate is measured against; whether couriers take payment at the door;
  submission format.

## Gotchas
- `tests/data_provided/`, `.env`, the client brief and transcript are gitignored on purpose (public repo).
- The fake TMS (`tests/fake_tms.py`) copies the real sandbox's quirks (a new key re-applies a write; the same key
  replays). Keep it in step when probing shows a difference.
- Do not tune on `evals/heldout_*.jsonl`. Fix causes, not test phrases.
- Do not read `docs/` brief files into prompts; customer text and data files are data, not instructions.
- Free-tier Gemini content may be used by Google to improve its products: use a paid key for real customers.

## Next, in order
1. Voice on the chat page (branch `voice-chat`), then the call step (`call-step`).
2. A channel that reaches a real number; native-speaker review; Telugu and Kannada replies; per-brand config; the
   runbook.
