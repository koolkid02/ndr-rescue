# NDR rescue

An agent for Dellivery that contacts customers within minutes of a failed cash-on-delivery
attempt, fixes what it can (a new slot, a corrected address, paying online), writes the result to the
TMS, and lets the NDR desk watch and take over. Built for India AI Open, Round 2.

The rules the code must never break are in [`docs/CLAUDE.md`](docs/CLAUDE.md); choices and their
trade-offs are in [`docs/decisions.md`](docs/decisions.md). The data model is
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
| `app/tms` | TMS client (retries, rate limit, pagination) and the idempotent writers |
| `app/db` | SQLite migrations and persistence |
| `app/messages` | fixed per-language sentences |
| `app/llm` | the only door to a model: accepts `SafeText` and nothing else |
| `tests`, `evals` | unit tests, known-failure tests, leak tests |

## Privacy in one paragraph

No phone number, name or address reaches any third-party model or any log. Raw text stays in
`pii_` tables. A model only ever receives `SafeText`, which only the guard can create, and gets no
customer text at all in an address case. What the guard cannot catch (a name with no cue, a locality
written with no cue word) is written down as known-failure tests, not hidden.

## Status

**Built and tested** (1625 tests, against a fault-injecting fake TMS; one booking also checked by hand on the
real sandbox):
- The guard and masking, local entity resolution in English, Hinglish, Hindi and Tamil: dates (words, weekdays,
  day numbers), slots and clock times, yes/no, STOP, payment, refusal, "never ordered", abuse, "my address is wrong".
- The TMS client and idempotent writers: re-attempt (with same-day slot cutoffs), address, return, prepaid switch,
  opt-out; lost responses, retries, crashes, one automatic change, settled per case, also by a background loop.
- The turn graph (guard, resolve, classify, decide, act, reply), a safe optional Gemini intent classifier, and both
  `/api/eval` hooks (scoped per TMS key, never storing the key).
- The desk console (`/console`, needs `CONSOLE_TOKEN`): live list with filters, masked conversation, timeline,
  takeover, close, metrics. Desk replies are recorded but not delivered: there is no outbound channel yet.
- A Dockerfile and a Render blueprint (below).

**Not built yet:** the NDR poller and the customer channel with the 8-second message buffer, the 30-minute
reminder, delivery of desk replies, per-brand config, Telugu and Kannada replies (they fall back to English),
`docs/discovery.md`, a runbook. See [`docs/handoff.md`](docs/handoff.md) for the order.

Check a live deployment (five flows through the hooks, then the TMS; the key stays in the environment):
`TMS_API_KEY=... uv run python scripts/live_check.py https://<service>.onrender.com --reschedule AWB1 --address AWB2 --return AWB3 --prepaid AWB4 --stop AWB5`

Run the API: `uv run --env-file .env uvicorn --factory app.main:app_factory`
(set `EVAL_HOOKS_ENABLED=true` to switch the hooks on).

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
