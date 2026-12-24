# Discovery note: NDR rescue pilot for Dellivery

About 18% of cash-on-delivery (COD) shipments fail on the first attempt. Each one that becomes a return (RTO) costs the brand ₹150–200 in freight, and brands are leaving over it. The desk reaches only about 35% of these customers, usually after the parcel is marked for return. **The main problem is speed and reach, so the pilot contacts every customer early and fixes what it can in chat.**

## Users

- **Customers** want a quick fix in their own language, without spam.
- **The NDR desk** (40 people) needs every conversation on one screen, and a way to step in.
- **The head of operations** needs rescues, cost per rescue, and no broken promises to brands.
- **Couriers** need one correct instruction per parcel.

## Process today

A delivery fails and the TMS records a reason. The desk then calls customers one by one from a spreadsheet. Most are not reached in time, and the parcel goes back. The 2,000 sample events (11–16 December, all COD) show why deliveries fail:

| Reason | Events | Usual fix |
|---|---|---|
| Customer not reachable | 757 (38%) | New slot |
| Address issue | 462 (23%) | Corrected address, then a slot |
| Asked for a later date | 270 (14%) | New slot |
| Refused | 266 (13%) | New slot or return |
| No cash | 245 (12%) | Pay online, or a new slot |

No language is recorded for 613 events (31%), so the agent opens in two languages and then follows the customer.

## Success metrics

| Metric | Today | 4-week target |
|---|---|---|
| RTO rate on pilot brands | 31% | Below 24% |
| Re-attempt success (delivered ÷ booked) | To measure | Above 70% |
| Median time from failed attempt to fix | To measure | Under 2 hours |
| Customers messaged within 30 minutes | To measure | All |
| Model and messaging cost per rescue | Not tracked | Under ₹10 |

A rescue is **booked** when the TMS confirms the change, and **delivered** only when the parcel arrives. If 31% and 24% share the same base, the target saves 70 returns per 1,000 shipments, or ₹10,500–14,000. Some parcels would have been delivered anyway, so we would compare against a small random group the agent does not contact.

**Must stay at zero:** duplicate bookings, messages after STOP, promises of refunds or discounts, and personal details sent to an outside AI model.

## Scope

**In:** chat in English, Hinglish, Hindi and Tamil; new slot, address correction, switch to prepaid, return and opt-out; one reminder, then the desk; a console with takeover, timeline and metrics. The customer confirms every delivery change before it is written to the TMS.

**Out, for now:**

- **Voice calls:** we cannot yet mask names and addresses in audio.
- **Production WhatsApp:** it needs a registered number and approved templates. The web chat proves the flow.
- **Location pins:** the TMS needs a written address.
- **Telugu and Kannada replies:** no sample chats or fluent reviewer yet.

## Main risks

| Risk | How we handle it |
|---|---|
| A lost TMS reply causes a double booking | One saved key per action, reused on retry, then a check before we say "done" |
| Personal data reaches the AI model | Masked on our side; address cases send no customer text. Names with no clue around them can still slip through |
| The customer is misread | Rules first, code makes every change, and the customer confirms |
| An opt-out is missed | Rules in four languages, backed by the model; unclear cases go to the desk |
| The TMS or model is down | Retries, fixed replies and a desk handoff |

## Questions for Dellivery

1. Is the 31% RTO rate a share of all COD shipments, or only of failed ones?
2. What are the same-day slot cut-offs? We assume 08:00, 11:00 and 15:00.
3. When a booking changes, does the courier see one entry or two?
4. What happens to a prepaid parcel if the customer never pays?

**Week 1 of a real rollout:** start with one or two brands. Check every wrong or duplicate change daily, plus time to first contact, reply rate, share solved without the desk, and opt-out rate. Add brands only if nothing on the "zero" list happens.
