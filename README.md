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
| `app/chat`, `app/console` | eval hooks, web chat, WhatsApp adapter; the desk console |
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

**Built and tested** (2155 tests and 22 known-failure tests, against a fault-injecting fake TMS; bookings also
checked by hand on the real sandbox):
- **Guard and masking.** Local masking of phone, pincode, UPI, email, links, coordinates, ID numbers, names, places
  and OTPs. A model never sees an address case's customer text, and no customer text when an address is detected.
- **Understanding.** Local rules in English, Hinglish, Hindi and Tamil: dates, slots, yes/no, STOP judged on
  intent, payment, refusal, "never ordered", abuse, complaints, small talk, discount and refund asks, typed
  addresses. An optional Gemini classifier (`LLM_PROVIDER=gemini`) sits behind the rules; a confident model
  `opt_out` counts as a real STOP.
- **Replies.** Fixed per-language sentences by default. Model-written text (`FREE_REPLIES`) is off by default and,
  when on, is checked before sending and falls back to the fixed sentence.
- **TMS.** Client with retries, `Retry-After`, 30/min per key, pagination; idempotent write-back for re-attempt,
  address, return (RTO), prepaid switch and opt-out; keys saved before sending, reused on every retry. A rescue
  counts only when the TMS confirmed the write.
- **Test hooks.** Both `/api/eval` hooks, scoped per TMS key, key kept in memory only.
- **Desk console** (`/console`, `CONSOLE_TOKEN`). Live list with filters, masked conversation, timeline, takeover,
  desk replies, close through the same writers, KPIs, an **AI health** tab (live model numbers, test scores from
  `evals/history.jsonl`, recent failures, prompt version) and a demo-case button.
- **Customer channels.** A web chat page (`/c/{token}`) and a Twilio WhatsApp sandbox adapter (off unless all four
  `TWILIO_*` values are set). All the replies of one turn go out as one message, at least 3 s apart, and a 429 is
  waited out and retried ([D30](docs/decisions.md)).
- **Poller and reminders.** The poller (`POLLER_ENABLED`, **off by default**) starts each open NDR once. One
  reminder after 30 minutes without a reply, the desk 30 minutes later; none at night (21:00 to 09:00 IST), none
  after STOP or a handoff, none for hook conversations.
- A Dockerfile, a CI workflow (tests, lint, types, and a job that builds the image and checks `/health`), a Render
  blueprint, and `scripts/live_check.py` for a deployed service.

**Eval scores** (Gemini `gemini-3.5-flash-lite`, prompt `e982e341`, run 24 Dec 2026 on a working tree one commit
before the last rule fixes, so rerun before quoting them; intent accuracy):

| Set | Rules only | With model |
|---|---|---|
| 279 sample messages | 93.5% | 96.1% |
| 59 held-out messages | 83.1% | 91.5% |
| 60 held-out conversations | 83.3% | 91.7% |

The held-out sets are never used to tune the bot. Run them: `uv run python -m evals.intent_eval`,
`evals.heldout_eval`, `evals.conversation_eval` (the model runs need `LLM_PROVIDER=gemini` and a key).

**Known gaps**
- No channel reaches a real customer's own number. The poller's openings wait in the chat thread or on a linked
  WhatsApp tester. A real channel (WhatsApp Business) is the next step.
- Hindi and Tamil sentences need a native speaker's review. Telugu and Kannada replies fall back to English.
- The same-day slot cutoffs are unconfirmed ([D17](docs/decisions.md)); how the payment link reaches the customer
  is open.
- No per-brand config, no cost-per-rescued-shipment report beyond the console estimate, no runbook yet.
- Voice notes and location pins are not read (the customer is asked to type).

**Free plan limits.** The free Render plan has no persistent disk, so the SQLite database and the in-memory
conversations are lost on every restart, redeploy and idle spin-down (about 15 minutes), and the first request
after that takes about a minute. Fine for the hooks and a demo; not for real customers (paid instance and a disk).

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
