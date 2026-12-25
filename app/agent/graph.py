"""The turn graph: guard -> resolve -> decide -> act -> reply, one customer message at a time.

State holds IDs, safe fields and cleared text only. Each node looks personal details up by ID
inside its own code (raw text, the customer's name) and never returns them. Decisions are plain
functions (app.agent.decide); this file only wires them to the database and the TMS.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.agent import address_actions
from app.agent.address_flow import AddressView
from app.agent.answers import answer_keys, dispute_key
from app.agent.conversation import Conversation
from app.agent.decide import REPEATS, Action, Booked, decide
from app.agent.reply_policy import QUESTION_FOR, Policy, choose, reject_reason
from app.agent.resolve.dates import today_ist
from app.agent.resolve.resolver import SafeFields, resolve
from app.agent.routing import address_claim, route
from app.agent.rules import DEFAULT_CUTOFFS, Cutoffs, RuleViolation, slots_left_today
from app.db import conversations as db
from app.llm.context import case_for_model
from app.llm.intent import IntentClassifier, IntentRequest
from app.messages.answers import REPEAT_LEAD
from app.messages.templates import AGAIN_OF, again_key, fmt_date, render
from app.privacy.masker import mask_turn
from app.privacy.model_gate import Purpose, address_detected, customer_text_for_model
from app.privacy.places import has_possible_name
from app.privacy.safe_text import GuardBlocked, SafeText
from app.tms.errors import TmsError

log = logging.getLogger("ndr.agent")

# no point saying "we cannot" when the conversation is ending or has already ended
# questions we ask the customer: the same one is never sent a third time in a row
ASKS = frozenset({
    "ask_when", "ask_day", "ask_slot", "invalid_date", "clarify", "ask_ampm", "night_time", "none_today",
    "slot_passed", "offer_prepaid", "propose_prepaid", "confirm", "confirm_from_time",
    "ask_address", "offer_options", "propose_rto", "bad_pincode", "pincode_not_served",
})  # fmt: skip
_NO_ANSWER = frozenset(
    {
        "opt_out",
        "handoff",
        "handoff_change",
        "soft_stop",
        "no_reply",
        "write",
        "pay_write",
        "rto_write",
        "address_write",
        "address_settle",
        "checking",
        "rto_done",
    }
)  # kinds that end or write something: a question asked alongside is not answered in front of them
_NO_REPEAT_CHECK = frozenset({"handoff", "handoff_change", "stop_ack", "done", "rto_done"})
_NO_CONCESSION_REPLY = frozenset({"opt_out", "handoff", "handoff_change", "soft_stop", "no_reply"})


class TurnState(TypedDict, total=False):
    conversation_id: str
    message_id: str
    trace_id: str
    language: str
    masked_text: SafeText | None
    blocked: bool
    block_reason: str | None
    fields: SafeFields
    view: AddressView
    address_seen: bool
    uncertain: bool
    claim: str | None
    model_text: str | None
    model_chat: bool
    info_q: str  # a question about the order the model recognised (rules did not)
    dispute: bool  # the model recognised a dispute of the attempt
    date_reason: str
    action: Action
    reply_keys: list[tuple[str, dict[str, str]]]
    replies: list[str]


@dataclass
class Runtime:
    conn: Any
    clock: Callable[[], datetime]
    retention_days: int
    conversations: dict[str, Conversation] = field(default_factory=dict)
    classifier: IntentClassifier | None = None
    cutoffs: Cutoffs = DEFAULT_CUTOFFS
    stop_confidence: float = 0.85
    free_replies: bool = False
    notify: Callable[[str, list[str]], None] | None = None  # shows the customer what the background pass says

    def today(self) -> date:
        return today_ist(self.clock())

    def slots_left(self) -> tuple[str, ...]:
        return slots_left_today(self.clock(), self.cutoffs)


def build_graph(rt: Runtime) -> Any:
    def conv_of(state: TurnState) -> Conversation:
        return rt.conversations[state["conversation_id"]]

    def audit(
        conv: Conversation, state: TurnState, node: str, decision: str, details: dict[str, Any]
    ) -> None:
        db.audit(rt.conn, conv.case_id, state["trace_id"], node, decision, details, rt.clock())

    # ------------------------------------------------------------------ guard
    def guard(state: TurnState) -> dict[str, Any]:
        conv = conv_of(state)
        raw = db.raw_text(rt.conn, state["message_id"])
        try:
            res = mask_turn([raw], db.customer_name(rt.conn, conv.case_id))
        except GuardBlocked as e:
            db.set_guard_result(rt.conn, state["message_id"], "blocked", None, e.rule_id, None)
            audit(conv, state, "guard", "blocked", {"rule_id": e.rule_id})
            return {"blocked": True, "block_reason": e.rule_id, "language": "unknown", "masked_text": None}
        msg = res.messages[0]
        db.set_guard_result(rt.conn, state["message_id"], "cleared", str(msg.text), None, msg.language)
        db.add_pii_entities(
            rt.conn, state["message_id"], [(d.type, d.rule_id, d.detector) for d in res.decisions]
        )
        audit(conv, state, "guard", "cleared", {
            "language": msg.language,
            "found": [[d.type, d.rule_id, d.detector, d.count] for d in res.decisions],
        })  # fmt: skip
        if msg.language != "unknown":
            conv.language = msg.language  # mirror the customer from here on
        return {
            "blocked": False,
            "language": msg.language,
            "masked_text": msg.text,
            "address_seen": address_detected(res.decisions),
            "uncertain": has_possible_name(str(msg.text)),
        }

    # ------------------------------------------------------------------ resolve
    def resolve_node(state: TurnState) -> dict[str, Any]:
        conv = conv_of(state)
        raw = db.raw_text(rt.conn, state["message_id"])  # local only: nothing here reaches a model
        res = resolve(raw, rt.today())
        f = res.safe
        if f.confirmation != "unknown" and not yes_no_pending(conv):
            f = replace(f, confirmation="unknown")  # "the size is wrong" is not a no: nobody asked yes or no
        if (
            conv.addr_check
        ):  # "is that right?": a yes is taken, a bare no starts the address flow, anything else moves on
            says_when = not isinstance(f.date, str) or f.slot != "unknown"
            if f.confirmation == "no" and not says_when:
                f = replace(f, claim_hint="address_wrong", confirmation="unknown")
            elif f.confirmation != "unknown":
                f = replace(f, confirmation="unknown")
            conv.addr_check = False
        by = {d.field: d for d in res.decisions}
        found: list[tuple[str, str, str]] = []
        if not isinstance(f.date, str):
            found.append(("date", f.date.isoformat(), by["date"].rule_id))
        if f.slot != "unknown":
            found.append(("slot", f.slot, by["slot"].rule_id))
        if f.opt_out != "none":
            found.append(("intent", f"opt_out:{f.opt_out}", by["opt_out"].rule_id))
        if f.confirmation != "unknown":
            found.append(("intent", f"confirm:{f.confirmation}", by["confirmation"].rule_id))
        db.add_resolved_entities(rt.conn, state["message_id"], found)
        view = AddressView(False, (), "", False)
        if conv.addr_stage in address_actions.ADDRESS_STAGES or address_claim(f):
            view = address_actions.merge_typed(rt, conv, res.address, f, raw)  # PII stays in pii_addresses
        audit(conv, state, "resolve", "ok", {
            "date": by["date"].outcome, "opt_out": f.opt_out, "confirmation": f.confirmation,
            "address": {"given": view.details_given, "missing": list(view.missing),
                        "pincode_problem": view.pincode_problem},
        })  # fmt: skip
        return {"fields": f, "date_reason": by["date"].outcome, "view": view}

    # ------------------------------------------------------------------ classify
    def classify(state: TurnState) -> dict[str, Any]:
        """Ask the model what the customer wants, but only where the rules found nothing to act on, the
        text is cleared, and no address is involved. Anything else leaves the deterministic path alone."""
        conv = conv_of(state)
        no_claim: dict[str, Any] = {"claim": None}
        f = state["fields"]
        if state.get("blocked") or f.opt_out != "none":
            return no_claim
        if f.claim_hint != "none":  # the rules know: a return, "never ordered" or abuse needs no model
            audit(conv, state, "classify", "rules", {"intent": f.claim_hint})
            return {"claim": f.claim_hint}
        if f.smalltalk != "none":  # hello, who are you, a bot, a scam: fixed replies, the rules know
            audit(conv, state, "classify", "rules", {"intent": f"smalltalk:{f.smalltalk}"})
            return no_claim
        if (
            f.info_q != "none" or f.dispute or f.wants_person
        ):  # a question about the order, a dispute, a person
            audit(conv, state, "classify", "rules", {"intent": f.info_q if f.info_q != "none" else "dispute"})
            return no_claim  # the rules know: answered by code from the order, no model
        if rt.classifier is None:
            return no_claim
        partial = conv.partial_day is not None or conv.partial_slot is not None
        decided = route(
            f,
            reason_code=conv.reason_code,
            stage=conv.stage,
            date_reason=state["date_reason"],
            partial=partial,
        )
        in_flow = (
            conv.addr_stage in address_actions.ADDRESS_STAGES
            or conv.rto_stage != "none"
            or conv.stage in ("confirming", "writing")
        )
        if decided.claim != "none" or in_flow or f.confirmation != "unknown":
            return no_claim  # the rules already know what this message is
        masked = state.get("masked_text")
        if masked is None:
            return no_claim
        text = customer_text_for_model(
            Purpose.GENERAL,
            masked,
            reason_code=conv.reason_code,
            address_detected=state.get("address_seen", True),  # unknown counts as "an address was seen"
            uncertain=state.get("uncertain", True),  # a possible name or place: no call
        )
        if text is None:
            return no_claim  # an address case, or an address in the message: the model sees nothing
        res = rt.classifier.classify(
            IntentRequest(
                text,
                state.get("language", "unknown"),
                conv.stage,
                conv.reason_code,
                case_for_model(
                    reason_code=conv.reason_code,
                    stage=conv.stage,
                    last_key=conv.pending_key or conv.last_key,
                    partial_day=conv.partial_day,
                    partial_slot=conv.partial_slot,
                    booked=(conv.booked.day, conv.booked.slot) if conv.booked else None,
                    language=conv.language,
                    turns=conv.turns,
                    today=rt.today(),
                    brand=conv.brand,
                    item=conv.item,
                ),
            )
        )
        db.add_llm_call(rt.conn, conv.case_id, state["trace_id"], "classify", res, rt.clock())
        audit(conv, state, "classify", res.status, {"intent": res.intent, "confidence": res.confidence})
        claim = res.intent
        if claim is not None and claim.startswith(
            "ask_"
        ):  # the model named a question: code writes the facts
            return {
                "claim": None,
                "info_q": claim.removeprefix("ask_"),
                "model_text": None,
                "model_chat": False,
            }
        if claim == "dispute":
            return {"claim": None, "dispute": True, "model_text": None, "model_chat": False}
        if claim == "opt_out" and res.confidence < rt.stop_confidence:
            claim = "opt_out_unsure"  # not sure enough to stop anyone: pause and flag the desk
        elif claim is None and res.low_intent == "opt_out":
            claim = "opt_out_unsure"  # named below the floor: still worth a person's look
        if f.concession and claim in ("refusal", "never_ordered"):
            claim = None  # asking for a refund is not refusing the order: never offer a return for it
        return {
            "claim": claim,
            "model_text": res.text if res.status == "ok" else None,
            "model_chat": res.chat,
        }

    # ------------------------------------------------------------------ decide
    def decide_node(state: TurnState) -> dict[str, Any]:
        conv = conv_of(state)
        if conv.stage == "writing":
            _settle(rt, conv)  # an earlier write was left unsure: look before saying anything
        action = decide(
            conv.context(rt.today(), rt.slots_left()),
            state["fields"],
            state["date_reason"],
            blocked=state.get("blocked", False),
            view=state.get("view"),
            claim=state.get("claim"),
        )
        audit(conv, state, "decide", action.kind, {"why": action.why})
        return {"action": action}

    # ------------------------------------------------------------------ act
    def act(state: TurnState) -> dict[str, Any]:
        conv, a = conv_of(state), state["action"]
        keys: list[tuple[str, dict[str, str]]] = []
        if a.kind not in REPEATS:
            conv.unclear = 0
            conv.last_help = False
        match a.kind:
            case "opt_out":
                keys += perform_opt_out(rt, conv, state["trace_id"], via="graph")
            case "handoff" | "handoff_change":
                handoff(rt, conv, a.why)
                keys.append((a.kind, {}))
            case "propose":
                assert a.day is not None and a.slot is not None
                conv.proposal, conv.stage = Booked(a.day, a.slot), "confirming"
                conv.partial_day = conv.partial_slot = None
                db.set_case(rt.conn, conv.case_id, "confirming")
                key = "confirm_from_time" if state["fields"].time_hint == "mapped" else "confirm"
                keys.append((key, {"date": fmt_date(a.day), "slot": a.slot}))
            case "write":
                assert a.day is not None and a.slot is not None
                keys += _write(rt, conv, state, a.day, a.slot)
            case "ask_slot":
                conv.partial_day = a.day
                keys.append(("ask_slot", {}))
            case "ask_day":
                conv.partial_slot = a.slot or conv.partial_slot
                keys.append(("ask_day", {}))
            case "ask_when":
                conv.proposal, conv.partial_day, conv.partial_slot = None, None, None
                conv.pay_stage = "none"
                conv.stage = "booked" if conv.booked else "asking"
                keys.append(("ask_when", {}))
            case "invalid_date":
                conv.partial_day = None
                conv.partial_slot = a.slot  # the slot they named is kept; the day is asked again
                conv.proposal = None
                if conv.stage == "confirming":
                    conv.stage = "booked" if conv.booked else "asking"
                    db.set_case(rt.conn, conv.case_id, "resolved" if conv.booked else "replied")
                keys.append(("invalid_date", {}))
            case "slot_passed" | "none_today" | "night_time" | "ask_ampm":
                conv.proposal = None  # nothing stays proposed that we are no longer going to book
                conv.partial_day = a.day if a.kind != "none_today" else None
                conv.partial_slot = None
                if conv.stage == "confirming":
                    conv.stage = "booked" if conv.booked else "asking"
                    db.set_case(rt.conn, conv.case_id, "resolved" if conv.booked else "replied")
                keys.append((a.kind, {"slots": "|".join(rt.slots_left())}))
            case "clarify" | "offer_prepaid" | "propose_prepaid":
                conv.unclear += a.why == "no_usable_details"  # asked again because nothing usable came back
                if a.kind != "clarify":
                    conv.pay_stage = "offer" if a.kind == "offer_prepaid" else "confirm"
                keys.append((a.kind, {}))
            case "pay_write":
                keys += _pay_write(rt, conv, state)
            case "ack_booked":
                if conv.booked:
                    keys.append(("done", {"date": fmt_date(conv.booked.day), "slot": conv.booked.slot}))
            case "checking":
                keys.append(("checking", {}))
            case "pincode_pending":
                keys.append(("pincode_pending", {}))
            case ("confirm_address" | "address_as_is" | "ask_address" | "bad_pincode" | "pincode_not_served"
                  | "confirm_new_address" | "address_write" | "address_settle"):  # fmt: skip
                keys += address_actions.run(
                    rt, conv, a, state["fields"], state["view"], state["trace_id"], handoff
                )
            case (
                "soft_stop"
            ):  # the model thinks they want to stop: no more automatic messages; the desk decides
                handoff(rt, conv, a.why)
            case "offer_options":
                conv.rto_stage = "none"
                keys.append(("offer_options", {}))
            case "propose_rto":
                conv.rto_stage = "confirm"
                conv.rto_reason = "customer_never_ordered" if a.why == "never_ordered" else "customer_refused"
                keys.append(("propose_rto", {}))
            case "rto_write":
                keys += _rto_write(rt, conv)
            case "no_reply":
                pass
        f = state["fields"]
        prefix: str | None = None
        if f.concession and a.kind not in _NO_CONCESSION_REPLY:
            prefix = "no_concession"  # we never promise it; then the pending question again
        elif a.why == "no_usable_details" and a.kind not in _NO_CONCESSION_REPLY:
            if f.smalltalk != "none":
                prefix = f"st_{f.smalltalk}"  # who are you, a bot, a scam, hello: said in fixed words
            elif state.get("claim") == "complaint":
                prefix = (
                    "apology"  # a complaint or mild anger: sorry, and carry on (only insults go to the desk)
                )
        if prefix is not None:
            asking = conv.stage == "asking" and conv.addr_stage == "none" and conv.rto_stage == "none"
            discount_only = (
                prefix == "no_concession" and not f.refund_ask and asking and a.why == "no_usable_details"
            )
            if discount_only and a.kind in ("clarify", "offer_prepaid", "offer_options"):
                conv.pay_stage = "none"  # nothing about paying online is pending any more
                keys = [
                    ("offer_options", {})
                ]  # a discount is declined, then a new day or a return; never prepaid
            elif a.kind == "clarify" and conv.stage == "confirming" and conv.proposal is not None:
                keys = [("confirm", {"date": fmt_date(conv.proposal.day), "slot": conv.proposal.slot})]
            elif a.kind == "clarify" or (a.kind == "offer_options" and prefix == "no_concession"):
                keys = [("ask_when", {})]  # nothing else was asked, or a refund alone: never offer a return
            keys.insert(0, (prefix, {}))
            if prefix != "no_concession":
                conv.unclear = max(0, conv.unclear - 1)  # an answered question is not a miss
        info_q = f.info_q if f.info_q != "none" else str(state.get("info_q", "none"))
        disputed = f.dispute or bool(state.get("dispute"))
        if (info_q != "none" or disputed) and a.kind not in _NO_ANSWER and not f.concession:
            answers: list[
                tuple[str, dict[str, str]]
            ] = []  # answered first, from the order: then the usual question
            if disputed:
                answers.append(dispute_key(rt.conn, conv))
                conv.disputed = True
                audit(conv, state, "dispute", "customer_disputes_attempt", {})
            if info_q != "none":
                answers += answer_keys(rt.conn, conv, info_q)
                if answers[-1][0] == "info_address" and conv.addr_stage == "none":
                    conv.addr_check = True  # we asked "is that right?": a no starts the address flow
            if prefix is None and a.why == "no_usable_details" and a.kind in ("clarify", "offer_options"):
                conv.rto_stage = "none"  # a question or a dispute is never a reason to offer a return
                if conv.stage == "confirming" and conv.proposal is not None:
                    keys = [("confirm", {"date": fmt_date(conv.proposal.day), "slot": conv.proposal.slot})]
                else:
                    keys = [("ask_when", {})]
            keys[0:0] = answers
            conv.unclear = max(0, conv.unclear - 1)  # an answered question is not a miss
        if a.kind in ("propose", "ask_slot", "ask_day", "write") and conv.rto_stage == "confirm":
            conv.rto_stage = "none"  # they chose another day over the return
        if a.kind in ("propose", "ask_slot", "ask_day", "write") and conv.pay_stage in ("offer", "confirm"):
            conv.pay_stage = "none"  # they chose another day over paying online
        return {"reply_keys": keys}

    # ------------------------------------------------------------------ reply
    def reply(state: TurnState) -> dict[str, Any]:
        conv = conv_of(state)
        conv.turns.extend(turn_kinds(state))  # after the model call: this turn is history for the next
        del conv.turns[:-12]
        texts: list[str] = []
        bases: list[str] = []
        for key, extra in state.get("reply_keys", []):
            asked = key
            picked: tuple[str, str, Policy] | None = None
            if len(state.get("reply_keys", [])) == 1 and state.get("model_text"):
                picked = _with_model_text(rt, conv, state, key, extra, compose(rt, conv, key, extra))
            if picked is not None and picked[2] is Policy.FREE:
                # the model answered and steered back: the question is not "asked" in its fixed form, so it
                # neither counts as a repeat nor makes the next fixed question the shorter wording
                conv.repeats, conv.last_sig, conv.last_key, conv.reworded = 0, None, None, False
                template, shown, used = picked
            else:
                sig = (AGAIN_OF.get(key, key), tuple(sorted(extra.items())))
                conv.repeats = conv.repeats + 1 if key in ASKS and sig == conv.last_sig else 0
                if conv.repeats >= 2:  # the same question a third time: a person takes over instead
                    handoff(rt, conv, "repeated_question")
                    key, extra, asked, sig = "handoff", {}, "handoff", ("handoff", ())
                conv.last_sig = sig
                if (
                    key != "handoff" and state["action"].why == "no_usable_details"
                ):  # asking again: nothing usable
                    key = again_key(key, conv.last_key)  # the same question as last time: shorter wording
                conv.last_key, conv.reworded = asked, key != asked
                if picked is not None and key == asked and picked[2] is Policy.MIXED:
                    template, shown, used = picked  # a warm line, then the fixed question
                else:
                    template, shown = compose(rt, conv, key, extra)
                    used = Policy.FIXED
            base = shown
            if base in conv.last_base and asked not in _NO_REPEAT_CHECK:
                # never the same sentence twice in a row: first the same question, reworded; then what we can
                # help with; and if that was just said and it is still unclear, a person
                conv.dup_streak += 1
                if conv.last_help or asked == "help_menu":
                    handoff(rt, conv, "repeated_question")
                    key, extra, asked = "handoff", {}, "handoff"
                    template, shown = compose(rt, conv, key, extra)
                    used = Policy.FIXED
                elif conv.dup_streak >= 2 and asked in ASKS:  # a question still not understood
                    key, extra, asked = "help_menu", {}, "help_menu"
                    conv.last_help = True
                    template, shown = compose(rt, conv, key, extra)
                    used = Policy.FIXED
                else:
                    leads = REPEAT_LEAD[conv.language if conv.language in REPEAT_LEAD else "en"]
                    lead = leads[(conv.dup_streak - 1) % 2]
                    template, shown = lead + template, lead + shown
            else:
                conv.dup_streak = 0
            bases.append(base)
            if used is Policy.FREE:
                conv.pending_key = conv.pending_key or key  # the model steered back to it: still pending
            elif asked != "handoff":
                conv.pending_key = asked
            conv.free_streak = conv.free_streak + 1 if used is Policy.FREE else 0
            if used is Policy.FREE and state["action"].why == "no_usable_details":
                conv.unclear = max(0, conv.unclear - 1)  # an answered chat is not a miss
            db.add_agent_message(rt.conn, conv.case_id, template, conv.language, rt.clock(), rendered=shown)
            texts.append(shown)
        conv.last_base = bases
        if conv.language:
            kept = conv.stage == "opted_out" and db.keeps_rescue(rt.conn, conv.case_id)
            db.set_case(  # a confirmed rescue stays resolved after a later STOP
                rt.conn, conv.case_id, "resolved" if kept else _case_state(conv), language=conv.language
            )
        audit(conv, state, "reply", "sent" if texts else "silent", {"count": len(texts)})
        return {"replies": texts}

    g = StateGraph(TurnState)
    for name, fn in (("guard", guard), ("resolve", resolve_node), ("classify", classify), ("decide", decide_node),  # noqa: E501
                     ("act", act), ("reply", reply)):  # fmt: skip
        g.add_node(name, fn)
    g.add_edge(START, "guard")
    g.add_edge("guard", "resolve")
    g.add_edge("resolve", "classify")
    g.add_edge("classify", "decide")
    g.add_edge("decide", "act")
    g.add_edge("act", "reply")
    g.add_edge("reply", END)
    return g.compile()


# ---------------------------------------------------------------------- helpers


def _with_model_text(
    rt: Runtime, conv: Conversation, state: TurnState, key: str, extra: dict[str, str], fixed: tuple[str, str]
) -> tuple[str, str, Policy]:
    """The model's text in the shape the policy allows, or the fixed reply we already have."""
    text = state.get("model_text")
    address_case = (
        conv.reason_code == "ADDRESS_ISSUE" or bool(state.get("address_seen")) or conv.addr_stage != "none"
    )
    policy = choose(
        key, has_text=bool(text), chat=state.get("model_chat", False), language=conv.language,
        address_case=address_case, free_streak=conv.free_streak, repeated=False, free_allowed=rt.free_replies,
    )  # fmt: skip
    why = reject_reason(text, conv.language, policy) if policy is not Policy.FIXED else None
    log.info("reply policy: %s%s", policy.value, f" rejected: {why}" if why else "")  # codes only, never text
    db.audit(
        rt.conn, conv.case_id, state["trace_id"], "reply", "policy",
        {"policy": policy.value, "rejected": why, "key": key}, rt.clock(),
    )  # fmt: skip
    if policy is Policy.FIXED or why or not text:
        return fixed[0], fixed[1], Policy.FIXED
    line = text.strip()
    if policy is Policy.FREE:
        return line, line, Policy.FREE
    q_template, q_shown = compose(rt, conv, QUESTION_FOR[key], extra)
    return f"{line} {q_template}", f"{line} {q_shown}", Policy.MIXED


def yes_no_pending(conv: Conversation) -> bool:
    """True when our last question wanted yes or no, the only time those words are an answer."""
    return (
        conv.stage == "confirming"
        or conv.addr_stage in ("confirm_file", "confirm_new")
        or conv.rto_stage == "confirm"
        or conv.pay_stage in ("offer", "confirm")
        or conv.awaiting_city  # a bare yes or no is then not taken as the city
        or conv.addr_check  # we showed the address (city and pincode) and asked: is that right?
    )


def turn_kinds(state: TurnState) -> list[tuple[str, str, str]]:
    """What the customer did this turn, as (kind, date, slot) from resolved fields: never their words."""
    f = state.get("fields")
    if f is None or state.get("blocked"):
        return [("other", "", "")]
    out: list[tuple[str, str, str]] = []
    day = "" if isinstance(f.date, str) else f.date.isoformat()
    slot = "" if f.slot == "unknown" else str(f.slot)
    if day or slot:
        out.append(("wants", day, slot))
    elif f.time_hint != "none":
        out.append(("time", "", ""))
    if f.confirmation in ("yes", "no"):
        out.append((str(f.confirmation), "", ""))
    if (
        f.has_house_number
        or f.has_landmark
        or f.has_city
        or f.pincode != "missing"
        or state.get("address_seen")
    ):
        out.append(("address", "", ""))
    if f.payment != "none":
        out.append(("payment", "", ""))
    if f.concession:
        out.append(("concession", "", ""))
    claim = f.claim_hint if f.claim_hint != "none" else (state.get("claim") or "none")
    if f.smalltalk != "none" or f.info_q != "none" or state.get("info_q", "none") != "none":
        out.append(("question", "", ""))
    if f.dispute or state.get("dispute"):
        out.append(("dispute", "", ""))
    if claim in ("refusal", "never_ordered", "abuse", "address_wrong", "off_topic", "complaint"):
        out.append((str(claim), "", ""))
    return out or [("other", "", "")]


def compose(rt: Runtime, conv: Conversation, key: str, extra: dict[str, str]) -> tuple[str, str]:
    """(template, text to send). A reply that shows the customer's address keeps "{address}" in the
    template, which is what is stored with the trail; the real text goes only to the customer."""
    fields = {"brand": conv.brand, "item": conv.item, "amount": str(conv.amount)}
    fields["start"] = "today" if rt.slots_left() else "tomorrow"  # no slot left today: say "from tomorrow"
    fields |= {k: v for k, v in extra.items() if k != "address"}
    token = extra.get("address")
    if token is None:
        text = render(key, conv.language, **fields)
        return text, text
    template = render(key, conv.language, **fields, address="{address}")
    shown = render(key, conv.language, **fields, address=address_actions.address_text(rt, conv, token))
    return template, shown


def _case_state(conv: Conversation) -> str:
    states = {"asking": "replied", "confirming": "confirming", "writing": "writing", "booked": "resolved",
              "rto_done": "resolved", "handoff": "handoff", "opted_out": "closed"}  # fmt: skip
    return states.get(conv.stage, "replied")


def handoff(rt: Runtime, conv: Conversation, reason: str) -> None:
    db.add_handoff(rt.conn, conv.case_id, reason, rt.clock())
    db.set_case(rt.conn, conv.case_id, "handoff")
    conv.stage = "handoff"
    conv.proposal = conv.pending = None


def _booked(rt: Runtime, conv: Conversation) -> None:
    if conv.booked is not None:
        conv.changes_used += 1
    conv.booked, conv.pending, conv.proposal = conv.pending, None, None
    conv.partial_day = conv.partial_slot = None
    conv.stage = "booked"
    outcome = (
        "prepaid" if conv.prepaid_done else "reattempt"
    )  # prepaid, then booked: the rescue is the prepaid
    db.set_case(rt.conn, conv.case_id, "resolved", outcome=outcome, resolved_at=rt.clock())


def close_opted_out(rt: Runtime, conv: Conversation, resolved_at: datetime | None) -> None:
    """The customer opted out. A booking, address fix or prepaid switch already confirmed stays a rescue and
    the case stays resolved (the opt-out is counted apart, from the opt-out table); else closed as opt_out."""
    if db.keeps_rescue(rt.conn, conv.case_id):
        db.set_case(rt.conn, conv.case_id, "resolved", resolved_at=resolved_at)
    else:
        db.set_case(rt.conn, conv.case_id, "closed", outcome="opt_out", resolved_at=resolved_at)


def perform_opt_out(
    rt: Runtime, conv: Conversation, trace_id: str, *, via: str
) -> list[tuple[str, dict[str, str]]]:
    """STOP. Block the number locally first, then tell the TMS, then send ONE polite acknowledgement
    and end the conversation. The closing audit event records whether the case was resolved (a
    booking had been confirmed) or not, against this order, so it can be looked up later."""
    now = rt.clock()
    resolved = conv.booked is not None
    db.add_opt_out(rt.conn, conv.phone_hash, conv.case_id, now)  # before any TMS call: it cannot fail us
    conv.stage, conv.proposal, conv.pending = "opted_out", None, None
    close_opted_out(rt, conv, now if resolved else None)
    tms: str
    try:
        tms = conv.optout.opt_out(conv.case_id, conv.ndr_id, conv.awb).status
    except Exception as e:  # the local block already holds; the TMS write is retried by recover()
        tms = f"error:{type(e).__name__}"
    db.audit(
        rt.conn, conv.case_id, trace_id, "close",
        "stopped_resolved" if resolved else "stopped_unresolved",
        {"ndr_id": conv.ndr_id, "awb": conv.awb, "booked": resolved, "tms_opt_out": tms, "via": via},
        now,
    )  # fmt: skip
    return [("stop_ack", {})]


def _rto_write(rt: Runtime, conv: Conversation) -> list[tuple[str, dict[str, str]]]:
    conv.rto_stage = "writing"
    out = conv.rto_writer.mark(conv.case_id, conv.ndr_id, conv.awb, conv.rto_reason)
    if out.status == "succeeded":
        conv.rto_stage, conv.stage, conv.proposal = "none", "rto_done", None
        db.set_case(rt.conn, conv.case_id, "resolved", outcome="rto", resolved_at=rt.clock())
        return [("rto_done", {})]
    if out.status == "handoff" or out.status == "failed":
        conv.rto_stage = "none"
        handoff(rt, conv, out.reason if out.status == "handoff" else f"tms_{out.reason}")
        return [("handoff_change" if out.status == "handoff" else "handoff", {})]
    return [("checking", {})]  # unknown: stays "writing" and is settled on the next message


def _pay_write(rt: Runtime, conv: Conversation, state: TurnState) -> list[tuple[str, dict[str, str]]]:
    """Switch to prepaid (the TMS sends the link), then read the shipment: a slot already on it means we are
    done, none means ask for a day and book it as a second, separate write."""
    conv.pay_stage = "writing"
    out = conv.pay_writer.switch(conv.case_id, conv.ndr_id, conv.awb)
    db.audit(rt.conn, conv.case_id, state["trace_id"], "act", "pay_write",
             {"status": out.status, "reason": out.reason}, rt.clock())  # fmt: skip
    if out.status == "failed" or out.status == "handoff":
        conv.pay_stage = "none"
        handoff(rt, conv, out.reason if out.status == "handoff" else f"tms_{out.reason}")
        return [("handoff_change" if out.status == "handoff" else "handoff", {})]
    if out.status != "succeeded":
        return [("checking", {})]  # unknown: stays "writing" and is settled on the next message
    return _pay_done(rt, conv)


def _pay_done(rt: Runtime, conv: Conversation) -> list[tuple[str, dict[str, str]]]:
    """The switch is confirmed (now, or by the background pass): carry on from what the shipment shows."""
    conv.pay_stage, conv.prepaid_done, conv.proposal = "none", True, None
    try:
        nxt = conv.client.get_shipment(conv.awb).next_attempt
    except TmsError:
        nxt = None  # cannot tell: ask for a day; booking the same slot again is harmless (same key)
    if nxt is None:
        conv.stage = "asking"
        db.set_case(rt.conn, conv.case_id, "replied")
        return [("pay_done_ask_when", {})]
    conv.booked, conv.stage = Booked(nxt.date, nxt.slot), "booked"
    db.set_case(rt.conn, conv.case_id, "resolved", outcome="prepaid", resolved_at=rt.clock())
    return [("pay_done_booked", {"date": fmt_date(nxt.date), "slot": nxt.slot})]


def _settle(rt: Runtime, conv: Conversation) -> None:
    """Re-check THIS case's booking that was left unsure. Only a verified booking changes what we say."""
    if any(o.status == "succeeded" for o in conv.writer.recover(conv.case_id)) and conv.pending is not None:
        _booked(rt, conv)


def _pincode_recheck(rt: Runtime, conv: Conversation) -> None:
    """Ask the TMS again about a pincode it could not check; if it answers, move the conversation on, put the
    next message (the address to confirm, or what is missing) in the thread, and push it to the channel."""
    keys = address_actions.recheck_in_background(rt, conv, handoff)
    texts: list[str] = []
    for key, extra in keys:
        template, shown = compose(rt, conv, key, extra)
        db.add_agent_message(rt.conn, conv.case_id, template, conv.language, rt.clock(), rendered=shown)
        texts.append(shown)
    if texts and rt.notify is not None:
        rt.notify(conv.case_id, texts)


def settle(rt: Runtime, conv: Conversation) -> None:
    """The background pass for one conversation: settle each write this case left unsure, with this
    case's own client, and bring the conversation in line with what the TMS shows. Sends nothing: the
    customer's next message gets the answer from the updated state."""
    cid = conv.case_id
    _pincode_recheck(rt, conv)
    conv.optout.recover(cid)
    booking = conv.writer.recover(cid)
    if conv.stage == "writing" and conv.pending is not None:
        if any(o.status == "succeeded" for o in booking):
            _booked(rt, conv)
        elif any(o.status in ("failed", "handoff") for o in booking):
            handoff(rt, conv, "tms_write_failed")
    addr = conv.addr_writer.recover(cid)
    if conv.addr_stage == "writing":
        if any(o.status == "succeeded" for o in addr):
            conv.addr_changes += 1
            conv.address_ok, conv.addr_stage = True, "done"
            db.set_case(rt.conn, cid, "replied")
        elif any(o.status in ("failed", "handoff") for o in addr):
            conv.addr_stage = "none"
            handoff(rt, conv, "tms_write_failed")
    rto = conv.rto_writer.recover(cid)
    if conv.rto_stage == "writing":
        if any(o.status == "succeeded" for o in rto):
            conv.rto_stage, conv.stage, conv.proposal = "none", "rto_done", None
            db.set_case(rt.conn, cid, "resolved", outcome="rto", resolved_at=rt.clock())
        elif any(o.status in ("failed", "handoff") for o in rto):
            conv.rto_stage = "none"
            handoff(rt, conv, "tms_write_failed")
    pay = conv.pay_writer.recover(cid)
    if conv.pay_stage == "writing":
        if any(o.status == "succeeded" for o in pay):
            _pay_done(rt, conv)
        elif any(o.status in ("failed", "handoff") for o in pay):
            conv.pay_stage = "none"
            handoff(rt, conv, "tms_write_failed")


def _write(
    rt: Runtime, conv: Conversation, state: TurnState, day: date, slot: str
) -> list[tuple[str, dict[str, str]]]:
    conv.stage, conv.pending = "writing", Booked(day, slot)
    db.set_case(rt.conn, conv.case_id, "writing")
    try:
        out = conv.writer.reschedule(conv.case_id, conv.ndr_id, conv.awb, day, slot)
    except RuleViolation as e:  # the date went stale (midnight) or the request broke a rule
        conv.stage, conv.pending, conv.proposal = ("booked" if conv.booked else "asking"), None, None
        db.audit(
            rt.conn,
            conv.case_id,
            state["trace_id"],
            "act",
            "rule_violation",
            {"reason": e.reason},
            rt.clock(),
        )
        if e.reason == "slot_passed":
            left = rt.slots_left()
            return [("slot_passed" if left else "none_today", {"slots": "|".join(left)})]
        return [("invalid_date", {})]
    db.audit(rt.conn, conv.case_id, state["trace_id"], "act", "write",
             {"status": out.status, "reason": out.reason}, rt.clock())  # fmt: skip
    if out.status == "succeeded":
        _booked(rt, conv)
        assert conv.booked is not None
        return [("done", {"date": fmt_date(conv.booked.day), "slot": conv.booked.slot})]
    if out.status == "handoff":
        handoff(rt, conv, out.reason)
        return [("handoff_change", {})]
    if out.status == "failed" and out.reason == "OPTED_OUT":
        db.add_opt_out(
            rt.conn, conv.phone_hash, conv.case_id, rt.clock()
        )  # the TMS says STOP: never message again
        conv.stage = "opted_out"
        close_opted_out(rt, conv, None)
        db.audit(rt.conn, conv.case_id, state["trace_id"], "close", "tms_opted_out",
                 {"ndr_id": conv.ndr_id, "awb": conv.awb}, rt.clock())  # fmt: skip
        return []
    if out.status == "failed":
        handoff(rt, conv, f"tms_{out.reason}")
        return [("handoff", {})]
    return [("checking", {})]  # unknown: stage stays "writing"; settled on the next message
