# Decisions and trade-offs

Newest facts first within each entry. Each says what was chosen, why, and what it costs.

## D1. Idempotency key is derived, not minted
Key = UUID5 of (NDR id, action, change number, date, slot). The note is not part of it. The row
is saved (absolute date, slot, change number) and committed before anything is sent.
- Why: the real sandbox only deduplicates on the key. Same key replays the first answer; a new key
  with the same request books again (second timeline entry, last write wins); no key books too.
- Cost: a customer who confirms the same thing twice gets a replay, never a second write. That is
  the point, but it also means a key must never be reused for a different intent: hence D2.

## D2. One automatic change after the customer confirms; everything else goes to the desk
The booking is change 0. The customer may confirm one change (change 1). After that, or when the
courier's run is already planned, the desk takes over.
- The change number is part of the key. Without it, Tue -> Wed -> Tue hashes the last request to the
  first key: the TMS replays "Tuesday", changes nothing, and we would tell the customer it is done
  while the shipment says Wednesday. A test demonstrates this.
- Same-day: a change goes to the desk if the current booking is for today or earlier, or the new date
  is today. This is a conservative reading; relax it if "same-day" meant only the first.
- After every write we read the shipment back and check next_attempt. If it does not match, we do not
  claim anything, record VERIFY_MISMATCH, and hand to the desk. We never say "changed" unverified.
- Trade-off accepted: the TMS has no "update" call, only another re-attempt (last write wins, both
  entries stay in the timeline). We have not seen what the courier app shows for a changed booking.
  Allowing one change reduces desk load; it is the one place a courier could see two entries.
- STOP must keep working at every point, including after a handoff. Detection is built; the opt-out
  write to the TMS is not yet.

## D3. No customer text to any model in an address case
No customer text, masked or not, for the whole of an ADDRESS_ISSUE case, for any message where an
address is detected, or when the reason code is not one we have classified. Masking cannot catch a
locality or city typed without a cue word; 12 such cases are tracked as known failures.
- Cost: address replies are written from the language, the situation and what is missing only.
- Gap: in a non-address case an uncued place name can still pass (documented in a test).

## D4. Names are PII, including other people's
CLAUDE.md wins over the earlier verbal decision. The customer's name is matched from the order
record; other names only by cue ("my wife X", "mera naam X"). A name with no cue slips through until
an Indic NER model is plugged in (the interface exists, nothing is installed). 13 cases are tracked.

## D5. No model in the first slice
Replies are fixed per-language sentences. This keeps hard rule 1 trivially true while the TMS side is
proven. A model goes in later behind app/llm and the SafeText gate.

## D6. Pilot data stays out of git
tests/data_provided/ is gitignored (the repo will be public). The Step 4 eval skips if it is missing.

## D7. Sandbox facts verified by probe (not in the docs page)
List: {data, page, per_page, total, next_page}. Shipment: status, next_attempt, opted_out, timeline.
Errors: {error: {code, message}}; 422 BAD_DATE / BAD_SLOT, 404, 401. A first call returned 500
"Upstream timeout" and the retry worked. Pincode: {valid, serviceable}; five digits is valid:false.
Not verified: the 429 and Retry-After shape (not provoked on purpose), and a Sunday inside the window.

## D8. The hooks slice: what it does and what it deliberately does not
Both /api/eval hooks work end to end for one reschedule: the NDR is read from the TMS with the
request's own key, the opening states brand, item and amount due, the customer confirms, the TMS is
written, the shipment is read back, and only then does the reply say it is booked. The key is held in
memory only and never logged, stored or echoed (not even in a validation error).
- Replies are fixed per-language sentences; no model is connected. English, Hinglish, Hindi and
  Tamil exist (Hindi and Tamil need a native speaker's check); Telugu and Kannada use English.
- If the customer's language is unknown the opening is English plus Hinglish, then we mirror.
- Not automated yet: address update, prepaid switch, RTO, abuse, the 30-minute reminder. For those
  reason codes the opening is polite and any reply goes to the desk. Opt-out is automated.
- A failure inside a turn never becomes a 500 or a half-done booking: it becomes a desk handoff,
  logged by error class only.

## D9. STOP: one polite acknowledgement, then the conversation ends  (decided)
The first message of every conversation says "Reply STOP to opt out." in the customer's language; the
keyword is the English word STOP everywhere, so the opt-out never depends on a native-language phrase.
On STOP the agent blocks the number locally first, tells the TMS, sends ONE acknowledgement, and goes
silent for good (no second acknowledgement, no reply to anything later).
- The case is closed with outcome opt_out, and a closing audit event is written against the order:
  stopped_resolved (a booking had been confirmed) or stopped_unresolved, with NDR id and AWB, so a
  later problem can be traced to this customer and order.
- STOP is checked first, in every stage, for every NDR reason, and even for a message the guard blocked
  or a turn that crashed. Tests cover each combination.
- "Don't message me" opts out in English, Hinglish, Hindi and Tamil (Telugu and Kannada are marked for a
  native speaker). Anger ("stop wasting my time", "don't bother me") is not an opt-out. When it is
  genuinely unclear ("please stop", "don't message me tomorrow") a person decides.
- The deterministic detector is the legal floor: offline, free, testable. It is frozen on purpose; see D11.
- Open: the TMS-side opt-out is retried by recover(), which nothing calls on a schedule yet, and
  conversations (and so the per-request TMS keys) are memory-only, so a restart loses the retry. The
  local block holds regardless.

## D10. Routing follows what the customer claims, not only the NDR reason
app/agent/routing.py maps a message to a tool: STOP first, then address, then reschedule; with no
recognisable claim the NDR reason picks the default tool. A claim for a tool that is not built goes to
the desk with the tool's name as the reason (tool_not_built:payment_mode), so every gap is countable.
- Built: opt-out, reschedule, address update. Not built: payment mode, RTO.
- Known weakness: abuse, off-topic, "can't pay cash" and "never ordered" have no recogniser, and a date
  word inside off-topic text ("cricket score today") is read as a reschedule claim. Strict xfail tests
  track each one; the LLM layer (D11) is the planned fix.

## D12. Address update (decided)
- **Address case: confirm before booking.** On ADDRESS_ISSUE the opening shows the address on file and
  asks if it is correct. If yes, book. If no, fix it first. A booking request that arrives before the
  address is confirmed keeps its date, confirms the address first, then offers that date.
- **Address and date in one message: address first, keep the date, then book it.**
- **What to ask for** comes from the courier remark, read in code and never sent to a model: pincode
  mismatch asks for the pincode, house number missing for the number, landmark needed for a landmark.
  Anything else asks for the full address. Parts add up across messages.
- **Confirm before writing, check before writing.** The new address is shown and the customer says
  yes; the pincode is checked with the TMS (`valid` and `serviceable`); the write is idempotent and is
  read back field by field. A lost response is settled by comparing the shipment's address, since the
  endpoint takes no note.
- **Bad pincodes: the second one goes to the desk.** This is the team's proposal and stays a loop guard
  on the typed path; revisit the number when the location pin (D14) exists.
- **No second address change (decided).** One automatic address update per case; any further change goes
  to the desk, the same rule as bookings. It stops a customer ping-ponging between two addresses, each
  of which is a TMS write the courier's route may already be planned around.
- **City rule (decided).** If the first three digits of the new pincode differ from the pincode on file,
  the city on file cannot be trusted, so the customer is asked for the city (a live run had paired a
  Bengaluru pincode with Mumbai). A short plain reply is taken as the city and shown for confirmation.
- **Corrections and the write (decided).** Corrections before the customer's "yes" are unlimited: each
  replaces the last and nothing is written. The "yes" writes once. Any change after that goes to the
  desk. Typed text must work without a location pin (D14).
- **No address ever lands in a non-PII place:** agent messages keep the `{address}` placeholder in the
  trail and the real text only in the PII table; the write row holds an address id; the pincode is
  redacted from request logs (a test caught that leak).
- Typed text only. A WhatsApp location pin is not handled yet.

## D11. Where an LLM may help (proposal, not built)
Principle: PII handling is deterministic; conversation may use an LLM.
- Stays deterministic: the guard, masking, the model gate, STOP, dates and the rules checks, and every
  TMS write. The model interprets and writes text; code checks the rules and acts.
- LLM candidates: recognising claims the lexicons cannot (payment, refusal, abuse, off-topic, messy
  Tamil/Telugu/Kannada), and writing natural replies.
- Constraints that do not move: it only ever receives SafeText, and no customer text at all in an
  ADDRESS_ISSUE case or when an address is detected, so in those cases routing stays deterministic. Its
  answer is a closed enum validated by code. It may only escalate toward safety (STOP, a person): it can
  never turn a deterministic opt-out into "no". Every call is logged without the text.

## D13. Unsettled TMS writes are retried on a schedule
A background loop calls recover() every RECOVER_INTERVAL_SECONDS (default 60, 0 = off), so a failed
opt-out sync, an unconfirmed booking or an unconfirmed address is retried without a new message. The
STOP itself is local and immediate. Limitation: per-request TMS keys are memory-only by rule, so a
process restart loses the ability to retry until the customer or the desk acts; a deployment key for the
TMS would close that.

## D14. Location pin (proposal, not built)
CLAUDE.md says to ask for a pin first and then only what is missing. A pin is the better primary path on
the real channel, but it does not remove the typed path:
- The test hooks must work from typed text alone, and some customers will not share a pin.
- A pin is coordinates, not an address. The TMS write needs line1, landmark, city and pincode, and it has
  no pin endpoint. A pin still leaves the house number and landmark to be typed.
- Getting a pincode from coordinates needs a lookup. Sending coordinates to a third-party geocoder would
  break hard rule 1, so it would have to be an offline pincode dataset (nearest centroid) that the
  customer then confirms, with the TMS pincode check as the final gate.
- Whether Twilio delivers WhatsApp location messages with latitude and longitude on this account has not
  been checked (send a pin to the sandbox number and read the payload).
The pin cuts bad pincodes and typing, so the loop guard rarely fires; it does not replace the guard.

## D15. Refusal and RTO (built) and the LLM intent layer (built, live run pending)
- **Refusal and RTO.** A refused case opens by asking why and offering a new day or a return. A customer
  who says they never ordered it, or do not want it, is offered the return and only a "yes" marks it RTO
  (written once, idempotent, read back as RTO_CONFIRMED). Naming a new day instead cancels the return.
  The sandbox does not guard against contradictions (an RTO leaves a booked slot in place, a re-attempt
  after an RTO is accepted), so the code does: an RTO after a booking, and anything after an RTO, go to
  the desk. The reason sent to the TMS is a fixed code, never the customer's words.
- **LLM intent layer** (docs/llm-intent-plan.md). A provider behind an interface (LLM_PROVIDER=gemini,
  LLM_MODEL=gemini-3.5-flash-lite per Google's model page; confirm with the first live call), a 1.5 s
  timeout, a confidence floor, a circuit breaker and a fallback to the rules on any failure. It only runs
  when the rules found nothing, the text is cleared, the case is not ADDRESS_ISSUE and no address was
  seen. It can name refusal, never-ordered, payment, abuse and off-topic; it can only ESCALATE a possible
  STOP to the desk (no more automatic messages), never decide STOP and never override a rules STOP. Every
  call writes tokens, cost in paise, latency and status to llm_calls, never the text.
- **Free-tier caveat:** Google's terms say free-tier content is used to improve its products and may be
  human-reviewed. Only masked text reaches it, but for real customers a paid key (same code) is advised.
- Rules-only baseline on the samples (first message, 279 conversations): 65.9% overall; en 67.4, hinglish
  69.0, hi 55.9, ta 70.2; about 12 ms; no cost. The with-model run needs the key and is run by the owner.

- **First live run (2026-12-22): it measured the breaker, not the model.** 4 calls timed out at 1.5 s, the
  breaker opened and 93 calls were skipped; 1 call succeeded (accuracy 65.9 -> 66.3, meaning nothing).
  Fixes: skipped calls no longer count in latency, the breaker can be turned off for a measurement
  (LLM_BREAKER_AFTER), calls can be paced under a free-tier rate limit (EVAL_PACE_SECONDS), and the Gemini
  "thinking" budget is opt-in (LLM_THINKING_BUDGET=0). Whether the model can answer inside 1.5 s from this
  network is still unmeasured; the timeout stays short and the rules stay the fallback until it is.
- **Thinking.** Google's docs: Gemini 3.x uses `thinkingLevel` (minimal, low, medium, high), and minimal is
  already the Flash-Lite default; `thinkingBudget: 0` is the 2.5-era switch. So thinking is probably not
  the source of the 1.1 s to 1.5 s+ latency seen. LLM_THINKING_LEVEL is opt-in for that family.

## D16: Prepaid switch (payment-mode)
- Flow: no cash -> offer (pay online via the TMS link, or another slot) -> customer picks online -> we ask
  "switch to prepaid? YES" -> only a yes writes `payment-mode {"mode":"prepaid"}` -> read the shipment: a
  `next_attempt` on it ends the case (outcome `prepaid`); none means ask day and slot and book it as a second
  write with its own key. A word like "UPI" is a choice, never the confirmation.
- We never ask for a UPI ID, never say a payment arrived, never mention discounts. The TMS sends the link.
- `COD_NOT_READY` now opens with `open_cod` (online or another slot). Detection is local (`resolve/payment.py`).
- PROBED on the real sandbox (2026-12-22): the write answers 200 with `payment_mode: PREPAID_PENDING` (not
  PREPAID), a `payment_link`, `next_attempt: null` on a fresh NDR; the same key replays and a new key gives
  the same result; any mode other than `prepaid` is 422 BAD_MODE (no way back to COD); a re-attempt after
  prepaid is accepted. The first GET of the shipment after the write returned 500 once: so a 2xx on the write
  is accepted even when the read-back fails, and a failed read only means we ask for the day. We verify with
  `startswith("prepaid")`. We never repeat the payment_link to a model; whether to show it to the customer
  is the open question about how the link reaches them.

## D17. Same-day slot cutoffs and clock times (2026-12-22)
- We deliver in slots and never offer or confirm clock times. A same-day slot is gone from its cutoff time
  onward, in IST: morning 08:00, afternoon 11:00, evening 15:00. **UNCONFIRMED: these are our defaults, not
  Dellivery's.** Configurable with `SLOT_CUTOFF_MORNING`, `SLOT_CUTOFF_AFTERNOON`, `SLOT_CUTOFF_EVENING`.
  Nothing is offered on a Sunday, and the TMS rule (today to +3 days) is unchanged.
- The cutoff is checked when a slot is proposed and again when the customer says yes (they may take a while),
  and once more inside `RescheduleWriter` just before the write (`slot_passed`). A refused slot keeps the day
  and asks for another slot; if nothing is left today the reply says "from tomorrow".
- With no slot left today every message that states availability, the opening included, says "from tomorrow"
  (`{start}` in the templates; "kal se", "कल से", "நாளை முதல்").
- Clock times (`resolve/clock.py`) only pick a slot, and the reply never repeats the time: 06:00-11:59 morning,
  12:00-16:59 afternoon, 17:00-20:59 evening, otherwise night (we say we do not deliver at night and list the
  three slots). A bare 1-5 is read as pm ("5 baje" is evening); a bare 6-12 is asked about unless a slot word
  settles it ("subah 10 baje"); ranges, several times, or a time that contradicts the slot word are asked about.
  "12 am" is night.
- Open: are the cutoffs right for Dellivery's courier runs, and is the mapping of hours to slots theirs?

## D18. Bug-fix round (2026-12-22)
- **Settling is per case.** `recover(case_id)` on every writer only touches that case's unsettled writes, with that
  conversation's own client and TMS key. The background pass (`graph.settle`) applies the result to the
  conversation (booked, address done, return done, prepaid done) and sends nothing.
- **Eval hooks are scoped by TMS key.** A keyed hash of the key is folded into the stored NDR id, the idempotency
  keys and the phone hash, so cases, local writes and opt-outs are separate per key; the key itself is never
  stored. Known limit: `shipments` and address rows are keyed by AWB, so the same AWB under two keys would share
  them (the sandbox gives each key its own AWBs). Starting an AWB again begins a fresh conversation and always
  opens, unless that key's customer opted out.
- **Claims by rules** (`resolve/claims.py`): return, cancel, "don't want it", "never ordered" and abuse are
  recognised locally in English, Hinglish, Hindi and Tamil, so they work with no model and for ADDRESS_ISSUE.
  A money word in the same clause ("paise wapas", "cash nahi chahiye") is not a refusal. Abuse hands off to the
  desk with no TMS write; a refusal only proposes the return, and only a YES writes it.
- **Concessions:** a request for a refund, discount or free delivery gets "I can't arrange that here" and then the
  pending question. The sentence avoids the words our promise test forbids.
- **Concurrency:** one lock per conversation; the service lock only guards dictionaries. The shared SQLite
  connection locks each statement and commit and reads SELECTs to the end under the lock. The model call is
  never made while holding a lock.
- **Model timeout:** 8 s in total, the 503 retry included.

## D19. What the model is sent (2026-12-22)
- **No earlier customer text, masked or not.** Each earlier turn becomes tags from a closed list in
  `app/llm/context.py`, built from resolved fields only ("[customer: wants tomorrow evening]", "[customer: shared
  address]", "[customer: said no]"); the last 6 are sent, dates relative to today. Only the newest message goes as
  masked text, inside `<message>` tags, with `<` and `>` removed so it cannot close the tag. We chose tags over
  "the last 6 masked messages" because masking cannot catch every locality or name, and a leak would be repeated
  on every later call.
- **Case summary** (code-written): stage, the last question we asked, the day and slot so far, what is booked,
  language. The system prompt holds the role, the rules and the approved facts, never customer text.
- **ADDRESS_ISSUE: no request at all** (no summary, no history, no text). `case_for_model` also returns None for it.
- **Local place list** (`app/privacy/places.py`): about 450 Indian cities and localities, a few native-script
  names, multi-word places, and a fuzzy match (one edit; two for words over 8 letters) for words of 5+ letters,
  with an exemption list of ordinary words. Placeholder `{place}`. A place, even a fuzzy one, means no model
  call for that message. The list is general knowledge, not exhaustive.
- **Names:** "give it to Rahul", "Rahul ko de dena", "Rahul will collect" (also Hindi and Tamil) become `{name}`;
  a role or pronoun ("the guard", "mujhe") is not a name. A capitalised Latin word that is not at the start of
  a sentence, not an acronym and not a known word is an *uncertain name*: the model is not called and the fixed
  reply is used. A name in lower case or in another script, with no cue, is still not caught: the known gap.
- **OTP** next to the word "OTP" (English, Hindi, Tamil, Telugu, Kannada) is `{otp}`, not `{pincode}`. In the
  database a place is stored as an `address` entity and an OTP as `id_number` (no schema change).
- Tests read the whole request body (system prompt, config, case, tags, message) for PII.
- Open: the eval was last run at 98.2% (rules plus model, 8 s). Rerun it with the new gate and compare; more
  messages now skip the model (any capitalised unknown word), so expect the model's share to fall a little.


## D20. Model opt_out, yes/no words, held-out set (2026-12-22)
- **A confident model opt_out is a real STOP.** At or above `LLM_STOP_CONFIDENCE` (0.85) the code does what it
  does for a rules STOP: local block first, then the TMS opt-out, one acknowledgement, silence after. Below it,
  and also when the model names opt_out under the 0.6 floor, nothing is written: the conversation is paused and
  the desk is flagged (`llm_suspects_opt_out`). A failed or slow call stops nobody. This replaces "the model may
  only escalate": the model still never writes anything itself, code checks the confidence and acts.
- **Yes/no words are an answer only when we asked a yes/no question** (booking confirm, address confirm, return
  confirm, prepaid offer/confirm, or the city question where a bare yes/no must not become a city). Anywhere else
  "wrong", "no" and "ok" inside a sentence are not an answer, so "the size is wrong for me, take it away" reaches
  the model and becomes a return proposal.
- **Money dates:** a day tied to salary or money ("salary comes on friday") is dropped as a delivery day and read
  as no cash (offer prepaid or another slot).
- **Held-out set** (`evals/heldout_messages.jsonl`, 60 messages, 15 per language, `evals/heldout_eval.py`):
  written after the rules were frozen and not used to tune anything. Rule fixes follow causes, never phrases
  copied from this set. First score, rules only: 81.7% (sample set: 93.5%).

## D21. Reply policy: FREE, MIXED, FIXED (2026-12-22)
- **One call, intent and text.** The Gemini call that classifies a message also returns `chat` (greeting, "who are
  you", scam doubt, complaint, anger, off-topic or general question) and `text`. It only happens where the rules
  found nothing, the text is cleared and no address or possible name is involved, so messages the rules
  understand skip Gemini, and an ADDRESS_ISSUE case or an address message never gets model text.
- **FREE** (`chat` true, on a question key such as clarify, ask day or slot, offer prepaid or options): the model's
  text is the whole reply and must end with a question that steers back. **MIXED** (an unclear message, asking for a
  day, slot or time detail): the model's one line, then the fixed question. **FIXED**: confirmations, done, return,
  payment writes, STOP, refund and discount replies, every address key, handoff, repeated questions, Telugu and
  Kannada.
- **The text is never trusted.** `app/agent/reply_policy.reject_reason` throws it away for: braces or tags, a link,
  money, any digit, a date or day word, a promise word (refund, discount, free, cashback, guarantee...), a
  "booked/done/confirmed" claim, a request for an address, phone, UPI or OTP, the wrong language or script, more
  than 40 words, a FREE text that does not end in a question, or a MIXED line that asks one or runs past one
  sentence. Then the fixed reply is sent and the audit row records only the code. Tamil "நாளை" also means "a day"
  (accusative), so a Tamil text with it is rejected: safe, and the fixed reply is sent.
- **After two FREE replies in a row the fixed question is used.** A FREE reply is an answered chat: it does not
  count as "did not understand" and does not turn the next fixed question into its shorter wording.
- Approved facts the model gets: brand and item name, the language, the last question asked. No amount.
- Cost: the call now returns text, so output tokens rise (max 200); compare cost and latency in the eval.
- **Review fix:** the model was told "last question asked: none" for the first message and after any FREE reply, so
  it could not steer back. `Conversation.pending_key` now holds the question still waiting for an answer (kept by
  a FREE reply), and the opening question comes from the NDR reason (`OPENING_QUESTION`).

## D22. Safer model text, fixed small talk, complaints (2026-12-23)
- **FREE_REPLIES** (default off). Off: the model never writes a whole reply; at most one warm line plus the fixed
  question. On: FREE as in D21. Render sets it to "false".
- **The model's text may only** show empathy, say it is the brand's automated delivery assistant, say the message
  is genuine and ask the pending question. Rejected (`reply_policy.reject_reason`): commitments (will, 'll,
  won't, I've, going to, "kar diya", "कर ली है", Tamil first-person endings), claims about the parcel, courier,
  manager or team, money in any wording, claiming to be human, and an "I am..." sentence that does not say
  "assistant". "Feel free" is allowed. The same limits are in the system prompt. Rejected text means the fixed reply.
- **Fixed replies, no model:** hello, who are you, are you a bot ("I'm an automated assistant"), is this a scam, in
  English, Hinglish, Hindi and Tamil (`resolve/smalltalk.py`, templates `st_*`). The reply is the fixed answer then the
  pending question, also in address cases; it does not count as "not understood".
- **Complaints and mild anger** (new intent `complaint`): an apology, then the pending question. Only insults
  (`abuse`, rules or model) go to the desk.
- **A refund request alone never offers a return:** the reply is "I can't arrange that" then the day-and-slot
  question; a model "refusal" on a message the rules read as a refund request is dropped. "I don't want it, give me a
  refund" still proposes the return (a yes is needed to write it).
- **STOP:** "don't call, message me" and "don't message my wife, message me" are not opt-outs (a request to be
  messaged, or a marked third party: "my brother", "bhai ko", "தம்பிக்கு"). A bare "bhai", "brother" or "தம்பி" is
  how people address us, so "bhai message mat bhejo" is a STOP. In doubt, STOP.
- Not done: the three approved warm lines for rejected text (the user stopped reply polishing).

## D23. Console, customer chat, demo (2026-12-23)
- **Rescued needs the TMS.** A case counts as rescued only if its outcome (reattempt, address_update, prepaid) has a
  succeeded `tms_writes` row of that kind; anything else shows as "unconfirmed outcomes". Prepaid then booked counts
  as prepaid. A desk close as reattempt, address update, prepaid or return goes through the same write-ahead writers
  (checked day or address, Idempotency-Key, read-back); if the write cannot be made or confirmed, or there is no live
  TMS connection after a restart, the case is recorded as `closed_no_tms_change` and does not count. Closing twice is
  refused (409). Migration 0002 adds that outcome (the `cases` table is rebuilt; the runner turns foreign keys off for
  it and checks them after).
- **KPIs** (`/api/console/metrics`): estimated savings, a range per rescue (`SAVING_PER_RESCUE_MIN/MAX`, 150-200, an
  estimate to replace with Dellivery's number) minus the running cost (model spend from `llm_calls`), split into
  booked (TMS-confirmed rescues) and delivered (only after the TMS says delivered: "Refresh delivered" reads each
  rescued shipment's status, for conversations still in memory); cost per rescue against the Rs 10 target; rescue rate
  by reason; median time to resolve; share of resolved cases that never needed the desk.
- **Customer chat page** `/c/<token>`: WhatsApp-style, polling every 3 s, one private link per conversation (the case
  id plus a keyed signature, nothing stored). Shows the customer's own words, the assistant and the desk. The desk's
  reply text is kept raw only in the PII table (30 days) so it can be shown to the customer as written; the console and
  the trail still show it masked.
- **Demo button**: five labelled sample cases (one per NDR reason) on an in-memory sample TMS (`app/demo/tms.py`), AWB
  "DEMO...", brand "Sample Store (DEMO)". They run the real agent and writers, never touch the configured TMS, are left
  out of the KPIs unless asked, and are capped at 30 so the button cannot fill the database.
- Not built: pushing messages to the customer (the page is polled), and a delivered signal without the live
  connection (it needs the NDR poller and a status refresh that survives restarts).

## D24. Twilio WhatsApp sandbox adapter (2026-12-23)
- Off unless `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_FROM` and `TWILIO_WEBHOOK_URL` are all set
  (environment only; hidden from `repr`). Webhook `POST /api/whatsapp/twilio` (set the same URL in the Twilio
  sandbox). It verifies `X-Twilio-Signature` (HMAC-SHA1 of the URL and the sorted fields), answers `<Response/>` at
  once, and handles the message and sends the replies afterwards (the model can take 8 s). No new dependency: the
  form is parsed by hand and the REST call is plain `urllib`.
- Duplicates: the Twilio `MessageSid` is stored as the message's `provider_message_id` (unique), so a repeat is
  ignored; for voice notes and pins, which store nothing, an in-memory set of recent ids does it.
- A tester's number links to a labelled demo case (`pii_channel_links`, migration 0003, PII table only; never in logs
  or the trail). A new number gets a demo case and its opening; "demo" or "restart" starts another; after a restart
  a lost conversation starts a new demo case. A desk reply to a linked case is pushed to the number.
- Voice notes and any file: a fixed "please type" reply, never read, never sent to a model, nothing stored. A
  location pin: dropped (the coordinates are not stored or logged), and the customer is asked to type the address.
- The eval hooks are untouched and never send through WhatsApp. Open: Twilio's sandbox needs each tester to send its
  join code first; the number format is whatever Twilio sends (`whatsapp:+91...`).

## D25. Opted-out customers and kept rescues (2026-12-23)
- A desk reply is refused (409, "Customer opted out") when the customer has sent STOP, on every channel. The check
  runs inside the conversation lock, right before the reply is stored or sent, so a STOP being handled at the same
  moment wins; the WhatsApp push checks again. The console marks the case "Customer opted out" and disables the box.
- A rescue that was confirmed (a succeeded TMS write) stays a rescue and the case stays resolved if the customer sends
  STOP afterwards. Opted out is counted separately, from the opt-out table (customers, not outcomes).

## D26. A pincode the TMS could not check (2026-12-23)
- The typed address and pincode are kept (`conv.pin_unverified`); the customer is told it will be checked again and is
  never asked for that pincode again. The check is repeated on the next message and by the background loop. Once
  verified the address is shown with "Reply YES" (or what is still missing is asked for); if the TMS says it is not
  served the pincode is dropped and a new one is asked for. Nothing is written until the customer says YES to the
  shown address, and the writer checks the pincode again before it writes.
- The background pass puts its message in the customer's thread and pushes it through the channel (WhatsApp) if one is
  linked (`on_system_message`). A hook tester, who only sees replies to their own messages, gets it on their next one.
- `scripts/live_check.py` now asks the TMS for a serviceable pincode before the address flow and prints what the bot
  said when a flow fails (scrubbed of the key).

## D27. AI health tab (2026-12-24)
- **Live** numbers come from the database for a window (last hour, 24 hours, all, or since the last restart; demo
  cases left out unless ticked): customer messages, the share handled by rules (messages with no model attempt),
  model calls and failures by type (ok is not a failure; timeout, error, invalid, low_confidence, circuit_open and
  skipped are), median and nearest-rank p95 speed of attempts, cost in rupees, and rejected model replies by reason.
  The definitions are in `app/console/ai_health.py` and tested by hand-computed cases. No message text is read.
- **Test scores** are read only from `evals/history.jsonl` (committed, one line per run, totals only: date, commit,
  model, prompt version, dataset, scores by language, with and without the model). Each eval script appends a line when
  it finishes (`evals/history.py`; `EVAL_HISTORY=off` skips it). Missing file, no rows, or a run without the model all
  show "not run": nothing is made up. The file starts empty.
- **Recent failures**: AWB, failure type and what the bot did instead (from the turn's decision), newest first; a click
  opens the case. No message text.
- **Prompt version**: an 8-character hash of the system prompt, saved on every model call (migration 0004,
  `llm_calls.prompt_version`) and in every history line, so it changes whenever the prompt does.
- **CI**: `.github/workflows/ci.yml` runs the tests, ruff (lint and format) and mypy on every push and pull request.

## D28. Poller and reminders (2026-12-24)
- **Poller** (`app/poller.py`): off unless `POLLER_ENABLED=true`; it needs `TMS_API_KEY` in the environment (a missing
  key is a start-up error). Each run lists open NDRs through the shared per-key client (paginated, retried, inside the
  30-a-minute limit), starts each case once (a case that already exists is skipped; an opted-out shipment becomes a
  closed case with no message), and stops at `POLLER_MAX_PER_RUN` (20); the rest wait for the next run. It writes
  nothing to the TMS. The opening waits in the case's thread (private chat link, or WhatsApp for a linked number):
  there is still no channel that reaches a real customer's own number.
- **Reminders** (`ConversationService.run_reminders`, every `REMINDER_INTERVAL_SECONDS`, 0 = off): one reminder after
  `REMINDER_AFTER_MINUTES` (30) without a reply, then the desk (handoff `no_reply_after_reminder`) after
  `REMINDER_DESK_AFTER_MINUTES` (30) more. Never after STOP or a handoff or a desk takeover, never at night (IST,
  `REMINDER_QUIET_START`/`END`, default 21:00-09:00: it waits for the morning; the desk step is internal and may fall at
  night). A bad time setting stops the start-up. Checked inside the conversation lock just before sending.
- **Who gets them**: polled cases and WhatsApp-linked demo cases (`conv.reminders`). An eval-hook conversation never
  does, so the hooks behave exactly as before; a tester starting a polled AWB through the hook takes it back.
- Tests run on a fake clock; the rate limiter now reads that clock too (`monotonic` is injectable).
- Open: after a restart the in-memory conversations are gone, so reminders for them stop (the database keeps the
  count, so none is sent twice); and on the free plan the database itself is lost on restart.

## D29. Three small fixes, by cause (2026-12-24)
- **Discount-only** (a discount, coupon, free delivery or price cut, with no refund wording and nothing else to act on):
  declined, then "another day, or a return" (`offer_options`), never online payment, and any pending prepaid question
  is dropped. A **refund request** ("money back") is a separate flag (`refund_ask`): declined, then the day-and-slot
  question, never a return. A discount together with "I will pay online" still goes to prepaid.
- **Tamil small talk**: Tamil words run on with suffixes and vowel signs are not word characters, so a pattern ended
  mid-word: "இது என்ன" (what is this) matched the start of "இது என்னுடையது" (this is mine). The short Tamil patterns now
  have to end at the end of a word. A denial that the order is theirs is no longer small talk.
- **Address after we ask**: the parser finds an address only through cue words (road, street...). In the address
  stage, after we asked, the first clause that is a house number then a name ("22 Palm Grove", "Flat 7 Green Meadows")
  is taken as the first line, unless a time, duration, date, yes/no, payment or claim is in the message.

## D30. WhatsApp sending: one message a turn, paced, 429 retried (2026-12-25)
**Choice.** The replies of one turn go out as one WhatsApp message (joined by a blank line; a turn over 1500
characters is split at a reply boundary, since Twilio refuses a body over 1600). The sender keeps at least 3 seconds
between two messages it sends, under one lock, so the gap holds across threads. On a 429 it waits as long as
`Retry-After` says (5 s if the header is missing or unreadable, never more than 60 s) and sends the same message
again; a 5xx or network error waits 1 s. Four tries, then it gives up and logs the class and case id only. Other
4xx are not retried. **Why.** Several short messages in a row arrive out of order or trip the sender's rate limit.
**Cost.** A turn that needs a model call plus the 3 s gap feels slower; the web chat and the eval hooks are not
touched (they still return a list of replies).

## D32. The phone call (2026-12-25, branch `call-step`, off by default)
**Choice.** `app/chat/voice.py` is a channel like WhatsApp: Twilio calls the customer and what they press or say goes
through the same turn function (`handle`) as typed text. Masking, routing, booking and STOP are untouched; the phone only
turns a key into the words chat already understands ("tomorrow evening", "yes", "STOP"). **When.** At the desk step of
the reminder pass, one call before the hand-over; at once if Twilio reports a WhatsApp message failed or undelivered
(`WHATSAPP_STATUS_CALLBACK`, off by default). Never 21:00 to 09:00 IST (a call due then waits for 09:00), never after STOP
or when a person has the case, only to numbers in `CALLS_ALLOWED_NUMBERS`, only for polled and WhatsApp cases (never the
eval hooks). The `calls` table holds one row per case, so a second call cannot exist. **Never retried.** A lost answer to
"place a call" could ring the customer twice, so any error sends the case to the desk. **What it says.** Fixed sentences
(`voice_text.py`), each under 20 words, in English, Hinglish, Hindi or Tamil: automated assistant, the brand, "your
delivery". Never the name, address, item or amount, since someone else may pick up. **Keys.** 1 morning, 2 afternoon, 3
evening on the next day that has the slot, 0 a person, 9 STOP (a real STOP through the normal path); the choice is read
back and needs 1 to confirm. A change of address, a return or paying online is not for the phone: the chat link is sent
when the customer has a chat open, else the desk. **The model** gets 3 seconds on a call (`time_budget` in the Gemini
adapter, the only change outside the phone files), then the rules answer and the keys are offered again. **Safety.** Every
webhook is signature-checked; a repeat of the same turn gets the same TwiML and does nothing twice; no `<Record>`, no
recording parameters; no speech text or number in logs or the timeline (kinds and counts only). **Cost and risk.** Twilio
hears the raw audio to transcribe it (see `docs/discovery.md`). The Hindi and Tamil wording and voices are unreviewed, and
the real Twilio signature on the deployed service has not yet been seen: in the line test through a tunnel Twilio's
requests arrived with no `X-Twilio-Signature`.

## D33. Trial mode for unsigned voice webhooks, the demo button, and an assistant that answers (2026-12-25)
**Trial mode (a trade-off, trial accounts only).** In the line test through a tunnel, every request from Twilio arrived
with no `X-Twilio-Signature` (and none of Twilio's usual headers; one carried `Cf-Worker`). The signature check is the
only thing that proves a webhook is Twilio's, so it stays mandatory. `CALLS_TRIAL_MODE` (off by default) adds one narrow
exception for the voice webhooks only: an unsigned request is accepted if it carries (1) a random secret made for that one
call, in the URLs we gave Twilio when placing it, (2) our own account SID and (3) the call SID Twilio returned when we
placed it, and the call has not ended. The secret is 24 random bytes; only its hash is stored, and it is emptied the moment
the call ends (our hang-up or Twilio's status). A request with a signature that does not verify is refused in every mode.
WhatsApp stays strict. What this gives up: an attacker who learned a live call's URL (with its secret) and its call SID could
drive that one call until it ends. The risk is bounded by one call, minutes, an allowed number and the STOP rule. Turn it off
for any real deployment. In trial mode the placing request carries only To, From, Url and StatusCallback (a trial account
refused other fields); if Twilio refuses, its error number is logged, never the number or its message.
**Demo button.** A demo case can be rung from the console ("Call my phone") at `DEMO_CALL_NUMBER`, which must also be on
`CALLS_ALLOWED_NUMBERS`; no reminder wait, and a demo case may be rung again. STOP and the 21:00 to 09:00 rule still apply;
a case that is not a demo, or is finished, is refused. The number is never shown, logged or stored.
**Assistant, not a menu.** The call opens with "You can just tell me when you would like it, or press a key" and reads the
key list only after a misunderstanding or silence. The turn function's reply keys are exposed (`last_turn`) so the phone
can answer: who is this, a bot, a scam, a discount (no promise) in phone sentences with no item, name, address or amount.
"Why did it fail" and "I already paid" are not understood by the turn function, so the phone layer answers them (by reason
code; "the desk can check payments") and asks for a day and time. A reply the model wrote is spoken only where reply_policy
made it free and it passes a phone check (no digit, item or name); otherwise the fixed phone sentence is used.
The read-back is "say yes, or press 1".
