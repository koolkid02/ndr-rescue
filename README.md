# NDR rescue

An agent for Dellivery that messages customers within minutes of a failed cash-on-delivery attempt, fixes what it
can (a new slot, a corrected address, paying online), writes the result to the TMS, and lets the NDR desk watch and
take over. Built for India AI Open, Round 2.

**Live:** [desk console](https://ndr-rescue-d3td.onrender.com/console) (needs a token, shared privately) ·
[health check](https://ndr-rescue-d3td.onrender.com/health)

```mermaid
flowchart LR
    C[Customer message] --> M[Mask personal details]
    M --> R[Rules]
    R -->|understood| D[Decide]
    R -->|not sure: masked text only| G[Gemini]
    G --> D
    D --> Q[Ask the customer to confirm]
    Q -->|customer says YES| W[TMS write]
    W --> B[Read back from the TMS]
    B --> P[Reply to the customer]
    K[Desk console] -.->|takes over any case| D
```

The model only interprets and writes text. Code checks the rules and performs every TMS write, and only after the
customer says YES.

## Privacy

Personal details are masked on our side before any model call, and address cases send no customer text. Names or
places with no clue around them can still slip through; known-failure tests track this. No phone number, name or
address goes to any third-party model or any log. The rules are in [`docs/CLAUDE.md`](docs/CLAUDE.md).

## Evals

Written separately from the samples. We fixed some bugs they exposed, by cause, so later scores are slightly
optimistic.

| Set | Rules only | With model |
|---|---|---|
| 279 sample messages (intent accuracy) | 93.5% | 96.4% |
| 59 held-out messages (intent accuracy) | 83.1% | 93.2% |
| 60 held-out conversations (final TMS state) | 85.0% | 98.3% (59 of 60) |

The 60 conversations are scored on the final TMS state (was the right write made, or none), not on intent
accuracy, and they run against the fake TMS. Gemini `gemini-3.5-flash-lite`, run 25 Dec 2026. Run them with `uv run python -m evals.intent_eval`, `evals.heldout_eval`
and `evals.conversation_eval` (add `LLM_PROVIDER=gemini` and a key for the model column).

The choices and trade-offs are in [`docs/decisions.md`](docs/decisions.md) and the data model is
[`docs/schema.dbml`](docs/schema.dbml).

## Run it

```bash
uv sync                      # install (Python 3.12)
uv run pytest                # tests
uv run ruff check . && uv run mypy      # lint and types
cp .env.example .env         # then fill in the values
```

## How it is organised

| Path | What it does |
|---|---|
| `app/privacy` | the guard: masks PII locally, issues `SafeText`, decides what a model may see |
| `app/agent` | entity resolution (dates, slots, STOP, addresses), business rules, decisions |
| `app/chat`, `app/console` | eval hooks, web chat, WhatsApp adapter; the desk console |
| `app/tms` | TMS client (retries, rate limit, pagination) and the idempotent writers |
| `app/db` | SQLite migrations and persistence |
| `app/messages` | fixed per-language sentences |
| `app/llm` | the only door to a model: accepts `SafeText` and nothing else |
| `tests`, `evals` | unit tests, known-failure tests, leak tests |

## Status

**Built and tested** (2155 tests and 22 known-failure tests, against a fault-injecting fake TMS):
- Guard and masking; rules in English, Hinglish, Hindi and Tamil; optional Gemini classifier; fixed replies by default.
- TMS client with retries, rate limit and pagination; idempotent re-attempt, address, return, prepaid and opt-out writes.
- Both `/api/eval` test hooks; desk console with takeover, KPIs and an AI health tab.
- One automated phone call before the desk (Twilio Voice, `CALLS_ENABLED`, off by default, allowed numbers only; keypad or
  speech; `docs/decisions.md` D32). Web chat, Twilio WhatsApp sandbox adapter (one message a turn, 3 s apart, 429 retried), poller (off by default),
  one reminder after 30 minutes. Dockerfile, CI (tests, lint, types, Docker build and `/health`), Render blueprint.

**Known gaps**
- No channel reaches a real customer's own number yet; Hindi and Tamil wording needs a native speaker; Telugu and
  Kannada replies fall back to English.
- The same-day slot cutoffs are unconfirmed; no per-brand config, no runbook.
- **Free Render plan:** no persistent disk, so the database and open conversations are lost on restart, redeploy and
  idle spin-down (about 15 minutes), and the first request after that takes about a minute. Fine for the hooks and a
  demo, not for real customers.

Documents: [discovery note](docs/discovery.md) · [decisions D1 to D30](docs/decisions.md) ·
[handoff](docs/handoff.md) · [Render steps](docs/deploy-render.md).

Check a live deployment (five flows through the hooks, then the TMS; the key stays in the environment):
`TMS_API_KEY=... uv run python scripts/live_check.py https://<service>.onrender.com --reschedule AWB1 --address AWB2 --return AWB3 --prepaid AWB4 --stop AWB5`

Run the API: `uv run --env-file .env uvicorn --factory app.main:app_factory`
(set `EVAL_HOOKS_ENABLED=true` to switch the hooks on). Every setting is in `.env.example`.

## Docker

```bash
docker build -t ndr-rescue .
docker run -p 8000:8000 -e EVAL_HOOKS_ENABLED=true -e CONSOLE_TOKEN=change-me -e PHONE_HASH_KEY=change-me \
  -v ndr-data:/data ndr-rescue            # /health answers {"status":"ok"}
```

The image runs as a non-root user and keeps SQLite in `/data` (mount a volume to keep it).

## Deploy on Render (free)

[`render.yaml`](render.yaml) is a Blueprint for the free plan in Singapore. The free plan has no persistent disk,
so the database is lost on every restart, redeploy and idle spin-down (about 15 minutes without traffic, and the
first request after that is slow). That is fine for the test hooks and a demo, not for real customers: use a paid
instance with a disk for those. Steps are in [`docs/deploy-render.md`](docs/deploy-render.md).
