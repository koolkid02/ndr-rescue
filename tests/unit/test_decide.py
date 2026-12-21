"""decide() is a plain function: the same inputs always give the same action."""

from __future__ import annotations

from datetime import date

from app.agent.decide import Booked, Context, decide
from app.agent.resolve.resolver import resolve

MON, TUE, WED = date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23)


def act(text: str, **ctx: object):  # type: ignore[no-untyped-def]
    base = {"reason_code": "CUSTOMER_NOT_REACHABLE", "stage": "asking", "today": MON}
    r = resolve(text, MON)
    reason = next(d.outcome for d in r.decisions if d.field == "date")
    blocked = bool(ctx.pop("blocked", False))
    return decide(Context(**{**base, **ctx}), r.safe, reason, blocked=blocked)  # type: ignore[arg-type]


def test_stop_beats_everything_even_a_blocked_message_or_a_pending_confirmation() -> None:
    assert act("STOP").kind == "opt_out"
    assert act("stop bhejna band karo", blocked=True).kind == "opt_out"
    assert (
        act("haan, stop messaging me", stage="confirming", proposal=Booked(TUE, "evening")).kind == "opt_out"
    )


def test_an_ambiguous_stop_goes_to_a_person_not_a_guess() -> None:
    assert act("please stop").kind == "handoff"


def test_a_blocked_message_is_never_acted_on() -> None:
    assert act("kal shaam", blocked=True).kind == "handoff"


def test_details_become_a_proposal_and_nothing_is_written_yet() -> None:
    a = act("kal shaam")
    assert (a.kind, a.day, a.slot) == ("propose", TUE, "evening")


def test_only_a_yes_after_a_proposal_writes() -> None:
    p = Booked(TUE, "evening")
    assert act("haan", stage="confirming", proposal=p).kind == "write"
    assert act("nahi", stage="confirming", proposal=p).kind == "ask_when"
    assert act("hmm", stage="confirming", proposal=p).kind == "clarify"
    assert act("kal shaam", stage="asking").kind == "propose"  # saying it is not confirming it


def test_half_the_details_asks_for_the_other_half() -> None:
    assert act("parso").kind == "ask_slot"
    assert act("subah").kind == "ask_day"
    assert act("subah", partial_day=WED).kind == "propose"


def test_new_details_while_confirming_reconfirm() -> None:
    p = Booked(TUE, "evening")
    a = act("haan par parso subah", stage="confirming", proposal=p)
    assert (a.kind, a.day, a.slot) == ("propose", WED, "morning")


def test_one_change_is_allowed_then_the_desk() -> None:
    booked = Booked(TUE, "evening")
    assert act("parso shaam", stage="booked", booked=booked).kind == "propose"
    assert act("parso shaam", stage="booked", booked=booked, changes_used=1).kind == "handoff_change"


def test_a_change_on_the_day_goes_to_the_desk() -> None:
    a = decide(
        Context("CUSTOMER_NOT_REACHABLE", "booked", TUE, booked=Booked(TUE, "evening")),
        resolve("parso shaam", TUE).safe,
        "ok",
    )
    assert a.kind == "handoff_change"


def test_asking_for_what_is_already_booked_changes_nothing() -> None:
    assert act("kal shaam", stage="booked", booked=Booked(TUE, "evening")).kind == "ack_booked"


def test_a_write_in_doubt_is_never_reported_as_done() -> None:
    assert act("ok", stage="writing").kind == "checking"


def test_other_reasons_and_unclear_messages_go_to_the_desk() -> None:
    assert (
        act("ok", reason_code="ADDRESS_ISSUE", address_ok=False).kind == "confirm_address"
    )  # no claim: the reason decides
    assert act("ok", reason_code="COD_NOT_READY").kind == "offer_prepaid"  # no claim: the reason decides
    assert act("blah").kind == "clarify"
    assert act("blah", unclear=2).kind == "handoff"


def test_a_bad_day_is_named_not_guessed() -> None:
    assert act("next week").kind == "invalid_date"
    assert act("kal ya parso").kind == "ask_day"


def test_nothing_after_opt_out_or_handoff() -> None:
    assert act("kal shaam", stage="opted_out").kind == "no_reply"
    assert act("kal shaam", stage="handoff").kind == "no_reply"
