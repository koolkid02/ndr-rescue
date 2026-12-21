"""Routing: what the customer CLAIMS decides the tool, and STOP beats everything in every state.

Two questions, answered here in code:
  1. Does STOP reach the opt-out tool from every state, for every NDR reason, even for a message the
     guard blocked?                                      -> TestStop
  2. Does a reply route by the customer's intent even when it differs from the NDR reason?
                                                         -> TestIntentBeatsReason
"""

from __future__ import annotations

from datetime import date

import pytest

from app.agent.address_flow import AddressView
from app.agent.decide import Booked, Context, decide
from app.agent.resolve.resolver import resolve
from app.agent.routing import BUILT, REASON_DEFAULT, Tool, route

MON, TUE = date(2026, 12, 21), date(2026, 12, 22)
REASONS = [
    "CUSTOMER_NOT_REACHABLE",
    "FUTURE_DELIVERY_REQUESTED",
    "ADDRESS_ISSUE",
    "COD_NOT_READY",
    "CUSTOMER_REFUSED",
]
STAGES = ["asking", "confirming", "writing", "booked", "handoff"]  # opted_out is covered separately


def ctx(stage: str = "asking", reason: str = "CUSTOMER_NOT_REACHABLE", **kw: object) -> Context:
    extra: dict[str, object] = {}
    if stage == "confirming":
        extra["proposal"] = Booked(TUE, "evening")
    if stage == "booked":
        extra["booked"] = Booked(TUE, "evening")
    # an address case starts with the address unconfirmed; once a slot is proposed or booked it was settled
    extra["address_ok"] = reason != "ADDRESS_ISSUE" or stage in ("confirming", "booked")
    return Context(reason_code=reason, stage=stage, today=MON, **{**extra, **kw})  # type: ignore[arg-type]


def decide_text(text: str, **kw: object):  # type: ignore[no-untyped-def]
    blocked = bool(kw.pop("blocked", False))
    view = kw.pop("view", None)
    c = ctx(**kw)  # type: ignore[arg-type]
    r = resolve(text, MON)
    reason = next(d.outcome for d in r.decisions if d.field == "date")
    return decide(c, r.safe, reason, blocked=blocked, view=view)  # type: ignore[arg-type]


def route_text(text: str, reason: str = "CUSTOMER_NOT_REACHABLE", stage: str = "asking"):  # type: ignore[no-untyped-def]
    r = resolve(text, MON)
    date_reason = next(d.outcome for d in r.decisions if d.field == "date")
    return route(r.safe, reason_code=reason, stage=stage, date_reason=date_reason)


class TestStop:
    """STOP means opt out, from wherever the conversation is."""

    @pytest.mark.parametrize("stage", STAGES)
    @pytest.mark.parametrize("reason", REASONS)
    @pytest.mark.parametrize(
        "text",
        ["STOP", "stop", "stop bhejna band karo", "haan, stop messaging me", "do not message me again"],
    )
    def test_every_state_and_every_reason_reaches_the_opt_out_tool(
        self, stage: str, reason: str, text: str
    ) -> None:
        assert decide_text(text, stage=stage, reason=reason).kind == "opt_out"

    @pytest.mark.parametrize("stage", STAGES)
    def test_even_a_message_the_guard_blocked_still_opts_out(self, stage: str) -> None:
        assert decide_text("STOP", stage=stage, blocked=True).kind == "opt_out"

    def test_stop_outranks_a_date_and_an_address_in_the_same_message(self) -> None:
        text = "kal shaam, Flat 12 Gandhi Nagar near SBI ATM pincode 560038, stop messaging me"
        assert route_text(text).tool is Tool.OPT_OUT
        assert decide_text(text, stage="confirming").kind == "opt_out"

    def test_after_it_has_ended_there_is_silence_and_no_second_opt_out(self) -> None:
        assert decide_text("STOP", stage="opted_out").kind == "no_reply"
        assert decide_text("kal shaam", stage="opted_out").kind == "no_reply"

    def test_anger_is_not_an_opt_out_and_an_unclear_stop_goes_to_a_person(self) -> None:
        assert decide_text("stop wasting my time").kind != "opt_out"
        assert decide_text("please stop").kind == "handoff"  # never guessed either way

    def test_the_opt_out_tool_is_built(self) -> None:
        assert Tool.OPT_OUT in BUILT


class TestIntentBeatsReason:
    """The NDR reason is only a default. What the customer says decides."""

    @pytest.mark.parametrize("reason", REASONS)
    def test_a_day_and_slot_route_to_reschedule_whatever_the_reason(self, reason: str) -> None:
        r = route_text("kal shaam ko bhej do", reason)
        assert (r.tool, r.claim, r.why) == (Tool.RESCHEDULE, "reschedule", "claim")

    @pytest.mark.parametrize("reason", REASONS)
    @pytest.mark.parametrize(
        "text",
        [
            "Flat 12, Gandhi Nagar, near SBI ATM, pincode 560038",
            "SBI ATM ke paas",
            "house number 14",
            "mera pincode 560038 hai",
        ],
    )
    def test_address_details_route_to_address_update_whatever_the_reason(
        self, reason: str, text: str
    ) -> None:
        r = route_text(text, reason)
        assert (r.tool, r.claim, r.why) == (Tool.ADDRESS_UPDATE, "address", "claim")

    @pytest.mark.parametrize(("reason", "tool"), sorted(REASON_DEFAULT.items()))
    def test_with_no_claim_the_reason_picks_the_default_tool(self, reason: str, tool: Tool) -> None:
        r = route_text("ok", reason)
        assert (r.tool, r.claim, r.why) == (tool, "none", "reason_default")

    def test_the_claim_beats_the_reason_both_ways(self) -> None:
        assert route_text("Flat 12, Gandhi Nagar", "CUSTOMER_NOT_REACHABLE").tool is Tool.ADDRESS_UPDATE
        assert route_text("kal shaam", "ADDRESS_ISSUE").tool is Tool.RESCHEDULE
        assert route_text("kal shaam", "CUSTOMER_REFUSED").tool is Tool.RESCHEDULE
        assert route_text("kal shaam", "COD_NOT_READY").tool is Tool.RESCHEDULE

    def test_address_outranks_a_date_because_a_new_slot_on_a_wrong_address_fails_again(self) -> None:
        r = route_text("kal shaam, Flat 12 Gandhi Nagar near SBI ATM pincode 560038")
        assert r.tool is Tool.ADDRESS_UPDATE

    @pytest.mark.parametrize("text", ["23/12", "2 din baad", "parso 5 baje", "12-12-26 shaam"])
    def test_a_number_that_is_part_of_a_date_is_not_mistaken_for_an_address(self, text: str) -> None:
        assert route_text(text).tool is Tool.RESCHEDULE

    @pytest.mark.parametrize("reason", REASONS)
    def test_an_answer_to_a_pending_proposal_stays_with_reschedule(self, reason: str) -> None:
        assert route_text("haan", reason, stage="confirming").tool is Tool.RESCHEDULE
        assert route_text("nahi", reason, stage="confirming").tool is Tool.RESCHEDULE

    @pytest.mark.parametrize("reason", REASONS)
    def test_a_thank_you_after_a_booking_does_not_bounce_to_the_desk(self, reason: str) -> None:
        r = route_text("thanks", reason, stage="booked")
        assert r.tool is Tool.RESCHEDULE and r.why == "in_progress"
        assert decide_text("thanks", stage="booked", reason=reason).kind == "ack_booked"

    @pytest.mark.parametrize("reason", [r for r in REASONS if r != "ADDRESS_ISSUE"])
    def test_a_slot_claim_on_any_other_reason_becomes_a_proposal_not_a_handoff(self, reason: str) -> None:
        a = decide_text("kal shaam", reason=reason)
        assert (a.kind, a.day, a.slot) == ("propose", TUE, "evening")

    def test_on_an_address_case_the_address_is_confirmed_before_anything_is_booked(self) -> None:
        a = decide_text("kal shaam", reason="ADDRESS_ISSUE")
        assert (a.kind, a.why) == ("confirm_address", "address_first")  # the date is kept by the act step

    def test_once_the_address_is_confirmed_an_address_case_books_like_any_other(self) -> None:
        a = decide_text("kal shaam", reason="ADDRESS_ISSUE", address_ok=True)
        assert (a.kind, a.day, a.slot) == ("propose", TUE, "evening")

    def test_claims_for_tools_not_built_yet_go_to_the_desk_and_name_the_tool(self) -> None:
        assert decide_text("ok", reason="COD_NOT_READY").kind == "offer_prepaid"  # built since
        assert decide_text("ok", reason="CUSTOMER_REFUSED").kind == "offer_options"  # the RTO tool exists now

    def test_an_address_claim_enters_the_address_flow_not_the_desk(self) -> None:
        a = decide_text("Flat 12, Gandhi Nagar, pincode 560038", view=AddressView(True, (), "", True))
        assert (a.kind, a.why) == ("confirm_new_address", "ready")  # ready: show it and ask for a yes

    def test_a_bare_ok_on_an_address_case_asks_to_confirm_the_address_on_file(self) -> None:
        assert decide_text("ok", reason="ADDRESS_ISSUE").kind == "confirm_address"

    def test_the_registry_says_exactly_which_tools_exist(self) -> None:
        assert BUILT == {Tool.OPT_OUT, Tool.RESCHEDULE, Tool.ADDRESS_UPDATE, Tool.RTO, Tool.PAYMENT_MODE}


class TestClaimsWeCannotRecogniseYet:
    """Intents with no classifier yet. Each is the right tool once one exists; today they fall to the
    reason's default. Strict xfail: these start failing loudly the day a classifier is added."""

    @pytest.mark.xfail(reason="no refusal-intent classifier yet", strict=True)
    @pytest.mark.parametrize(
        "text",
        [
            "I never ordered this",
            "maine yeh order nahi kiya",
            "cancel it, I don't want it",
            "நான் ஆர்டர் செய்யவில்லை",
        ],
    )
    def test_never_ordered_or_refused_routes_to_rto(self, text: str) -> None:
        assert route_text(text, "CUSTOMER_NOT_REACHABLE").tool is Tool.RTO

    @pytest.mark.xfail(reason="no abuse or off-topic classifier yet", strict=True)
    @pytest.mark.parametrize(
        ("text", "claim"),
        [
            ("You people are useless idiots", "abuse"),
            ("Pagal ho kya", "abuse"),
            ("What is the cricket score today?", "off_topic"),  # today: "today" is read as a date claim
            ("Aaj match kaun jeeta?", "off_topic"),  # "aaj" likewise
        ],
    )
    def test_abuse_and_off_topic_are_their_own_claims(self, text: str, claim: str) -> None:
        assert route_text(text, "CUSTOMER_NOT_REACHABLE").claim == claim


class TestPrepaid:
    """no cash -> offer; online chosen -> confirm; yes -> write. Nothing is written before the yes."""

    def test_no_cash_offers_online_or_another_slot(self) -> None:
        a = decide_text("cash nahi hai", reason="CUSTOMER_NOT_REACHABLE")
        assert (a.kind, a.why) == ("offer_prepaid", "no_cash")

    def test_choosing_online_asks_for_a_confirmation_it_does_not_write(self) -> None:
        a = decide_text("UPI se kar dunga", reason="COD_NOT_READY", pay_stage="offer")
        assert (a.kind, a.why) == ("propose_prepaid", "chose_online")

    def test_a_claim_outside_the_offer_also_asks_first(self) -> None:
        assert decide_text("I will pay online", reason="CUSTOMER_NOT_REACHABLE").kind == "propose_prepaid"

    def test_only_a_yes_to_the_question_writes(self) -> None:
        assert decide_text("yes", pay_stage="confirm").kind == "pay_write"
        assert decide_text("UPI", pay_stage="confirm").kind == "propose_prepaid"  # a word is not a yes
        assert decide_text("no", pay_stage="confirm").why == "declined_prepaid"

    def test_naming_a_day_instead_leaves_the_prepaid_flow(self) -> None:
        a = decide_text("kal shaam", reason="COD_NOT_READY", pay_stage="offer")
        assert (a.kind, a.day, a.slot) == ("propose", TUE, "evening")

    def test_no_cash_with_a_day_is_a_booking(self) -> None:
        assert decide_text("cash nahi hai, kal shaam aana").kind == "propose"

    def test_after_prepaid_only_the_day_is_left(self) -> None:
        assert decide_text("cash nahi", prepaid_done=True).kind == "clarify"

    def test_an_unfinished_write_resumes_before_anything_else(self) -> None:
        assert decide_text("hello", pay_stage="writing").kind == "pay_write"

    def test_stop_beats_the_prepaid_flow_and_asking_again_ends_at_the_desk(self) -> None:
        assert decide_text("stop", pay_stage="confirm").kind == "opt_out"
        assert decide_text("hmm", pay_stage="offer", unclear=2).kind == "handoff"
