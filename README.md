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

Built and tested: the guard, entity resolution, the TMS client and writers (lost responses, retries,
crashes, one automatic change, STOP with one polite acknowledgement), routing by the customer's claim, persistence, the turn graph (guard, resolve, decide, act,
reply) and both `/api/eval` hooks for one reschedule, end to end against a fault-injecting fake TMS.
Address update (confirm what is on file, fix it, check the pincode, write once, read back) is built.
Not built yet: prepaid switch, RTO, abuse handling, the reminder, the ops console, a model behind
`app/llm` (plan in [`docs/llm-intent-plan.md`](docs/llm-intent-plan.md)). Telugu and Kannada fall back to English replies until a native speaker
supplies them. Nothing has run against the live sandbox end to end yet.

Run the API: `uv run --env-file .env uvicorn --factory app.main:app_factory`
(set `EVAL_HOOKS_ENABLED=true` to switch the hooks on).
