"""Re-attempt writes: exactly one booking per action, whatever goes wrong in between."""

from __future__ import annotations

from datetime import date

import pytest

from app.agent.rules import RuleViolation
from app.db import tms_writes as repo
from app.tms.writes import Outcome, idempotency_key, marker, note_for
from tests.conftest import AWB, CASE, NDR, World

TUE, WED = date(2026, 12, 22), date(2026, 12, 23)


class Crash(BaseException):
    """The process dies here. BaseException so no retry or except-clause can swallow it."""


def crash_once(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    real, calls = getattr(repo, name), {"n": 0}

    def wrapper(*args, **kwargs):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        if calls["n"] == 1:
            raise Crash
        return real(*args, **kwargs)

    monkeypatch.setattr(repo, name, wrapper)


def rows(w: World) -> list[repo.WriteRow]:
    return repo.for_case(w.conn, CASE, "reattempt")


# ------------------------------------------------------------------ the happy path and persistence


def test_a_confirmed_reschedule_books_once_and_is_verified(world: World) -> None:
    out = world.book(TUE)
    assert out == Outcome("succeeded", "ok")
    assert world.fake.next_attempt(AWB) == ("2026-12-22", "evening") and world.fake.applied(AWB) == 1
    assert [r.status for r in rows(world)] == ["succeeded"]


def test_the_absolute_date_and_slot_are_saved_before_anything_is_sent(world: World) -> None:
    seen: list[repo.WriteRow | None] = []
    world.fake.on_request = lambda req: seen.append(repo.get(world.conn, req.headers["Idempotency-Key"]))
    world.book(TUE)
    row = seen[0]
    assert row is not None and row.status == "sent"
    assert row.payload == {"awb": AWB, "date": "2026-12-22", "slot": "evening", "change_no": 0}


def test_the_note_carries_a_marker_and_no_personal_data(world: World) -> None:
    world.book(TUE)
    detail = world.fake.shipments[AWB]["timeline"][-1]["detail"]
    assert marker(rows(world)[0].key) in detail and detail.endswith(note_for(rows(world)[0].key))
    assert "Test Person" not in detail


# ------------------------------------------------------------------ lost responses, 500s, 429s


def test_a_lost_response_is_retried_with_the_same_key_and_books_once(world: World) -> None:
    world.fake.inject("reattempt", "drop")  # applied, then no answer
    assert world.book(TUE).status == "succeeded"
    keys = {r.idem_key for r in world.fake.posts()}
    assert len(world.fake.posts()) == 2 and len(keys) == 1
    assert world.fake.applied(AWB) == 1


def test_a_500_after_a_successful_write_books_once(world: World) -> None:
    world.fake.inject("reattempt", "500_after")
    assert world.book(TUE).status == "succeeded"
    assert world.fake.applied(AWB) == 1


def test_500s_before_the_write_are_retried_with_backoff(world: World) -> None:
    world.fake.inject("reattempt", "500", "500")
    assert world.book(TUE).status == "succeeded"
    assert world.clock.sleeps == [0.5, 1.0] and world.fake.applied(AWB) == 1


def test_429_honours_retry_after_and_books_once(world: World) -> None:
    world.fake.inject("reattempt", "429:2", "429:2")
    assert world.book(TUE).status == "succeeded"
    assert world.clock.sleeps == [2.0, 2.0] and world.fake.applied(AWB) == 1


def test_every_response_lost_is_settled_by_reading_the_shipment(world: World) -> None:
    world.fake.inject("reattempt", *["drop"] * 5)  # the first lands; all five answers are lost
    out = world.book(TUE)
    assert out == Outcome("succeeded", "reconciled")
    assert world.fake.applied(AWB) == 1 and len({r.idem_key for r in world.fake.posts()}) == 1


def test_nothing_landed_so_it_is_sent_again_with_the_same_key(world: World) -> None:
    world.fake.inject("reattempt", *["timeout"] * 5)  # five attempts, none reached the TMS
    out = world.book(TUE)
    assert out.status == "succeeded"
    assert world.fake.applied(AWB) == 1 and len(world.fake.posts()) == 6
    assert len({r.idem_key for r in world.fake.posts()}) == 1


def test_a_tms_that_stays_down_gives_unknown_never_done(world: World) -> None:
    world.fake.inject("reattempt", *["timeout"] * 5)
    world.fake.inject("shipment", *["timeout"] * 5)
    out = world.book(TUE)
    assert out == Outcome("unknown", "cannot_verify")
    assert [r.status for r in rows(world)] == ["sent"]  # kept: it may or may not have landed
    assert world.fake.applied(AWB) == 0
    # the TMS is back; a restarted process settles it with the same key
    assert world.restart().recover(CASE) == [Outcome("succeeded", "ok")]
    assert world.fake.applied(AWB) == 1 and len({r.idem_key for r in world.fake.posts()}) == 1


# ------------------------------------------------------------------ crashes between send and save


def test_crash_after_the_row_is_saved_but_before_it_is_marked_sent(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    crash_once(monkeypatch, "mark_sent")
    with pytest.raises(Crash):
        world.book(TUE)
    assert [r.status for r in rows(world)] == ["pending"] and world.fake.posts() == []
    assert world.restart().recover(CASE) == [Outcome("succeeded", "ok")]
    assert world.fake.applied(AWB) == 1 and len(world.fake.posts()) == 1


def test_crash_after_marked_sent_but_before_the_request_leaves(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def die(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise Crash

    monkeypatch.setattr(world.client, "reattempt", die)
    with pytest.raises(Crash):
        world.book(TUE)
    assert [r.status for r in rows(world)] == ["sent"] and world.fake.posts() == []
    assert world.restart().recover(CASE) == [Outcome("succeeded", "ok")]
    assert world.fake.applied(AWB) == 1 and len(world.fake.posts()) == 1


def test_crash_after_the_tms_applied_it_does_not_send_again(world: World) -> None:
    def die(awb: str) -> None:
        raise Crash

    world.fake.after_apply = die  # the TMS wrote it; we die before reading the answer
    with pytest.raises(Crash):
        world.book(TUE)
    world.fake.after_apply = None
    assert [r.status for r in rows(world)] == ["sent"] and world.fake.applied(AWB) == 1
    assert world.restart().recover(CASE) == [Outcome("succeeded", "reconciled")]
    assert len(world.fake.posts()) == 1 and world.fake.applied(AWB) == 1  # no second send


def test_crash_after_verifying_but_before_saving_the_result(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    crash_once(monkeypatch, "mark_succeeded")
    with pytest.raises(Crash):
        world.book(TUE)
    assert [r.status for r in rows(world)] == ["sent"]
    assert world.restart().recover(CASE) == [Outcome("succeeded", "reconciled")]
    assert len(world.fake.posts()) == 1 and world.fake.applied(AWB) == 1


def test_recover_is_a_no_op_when_nothing_is_pending(world: World) -> None:
    world.book(TUE)
    assert world.restart().recover(CASE) == []


def test_another_booking_is_not_stacked_on_one_that_may_have_landed(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    crash_once(monkeypatch, "mark_sent")
    with pytest.raises(Crash):
        world.book(TUE)
    out = world.restart().reschedule(CASE, NDR, AWB, WED, "evening")
    assert out == Outcome("unknown", "other_write_unsettled") and world.fake.posts() == []


# ------------------------------------------------------------------ replays and the change flow


def test_a_repeated_confirmation_does_not_write_again(world: World) -> None:
    world.book(TUE)
    again = world.book(TUE)
    assert again == Outcome("succeeded", "replayed", True)
    assert len(world.fake.posts()) == 1


def test_tue_to_wed_to_tue_allows_one_change_then_the_desk(world: World) -> None:
    assert world.book(TUE).status == "succeeded"
    assert world.fake.next_attempt(AWB) == ("2026-12-22", "evening")

    assert world.book(WED).status == "succeeded"  # the one automatic change
    assert world.fake.next_attempt(AWB) == ("2026-12-23", "evening")

    back = world.book(TUE)  # a third booking: not automatic
    assert back == Outcome("handoff", "change_limit")
    assert world.fake.next_attempt(AWB) == ("2026-12-23", "evening")  # still Wednesday: not claimed
    assert len(world.fake.posts()) == 2 and world.fake.applied(AWB) == 2
    assert [r.payload["change_no"] for r in rows(world)] == [0, 1]
    assert len({r.idem_key for r in world.fake.posts()}) == 2


def test_why_the_change_number_is_in_the_key(world: World) -> None:
    world.book(TUE)
    world.book(WED)
    first_key = rows(world)[0].key
    tue = {"date": "2026-12-22", "slot": "evening"}
    assert first_key == idempotency_key(NDR, "reattempt", 0, tue)
    assert idempotency_key(NDR, "reattempt", 2, tue) != first_key
    # without it, a third "Tuesday" would reuse the first key: the TMS would replay the old answer,
    # change nothing, and we would believe Tuesday was booked while the shipment still says Wednesday
    world.client.reattempt(AWB, TUE, "evening", idempotency_key=first_key, note="n")
    assert world.fake.next_attempt(AWB) == ("2026-12-23", "evening") and world.fake.applied(AWB) == 2


def test_a_repeated_change_confirmation_does_not_write_again(world: World) -> None:
    world.book(TUE)
    world.book(WED)
    assert world.book(WED) == Outcome("succeeded", "replayed", True)
    assert len(world.fake.posts()) == 2


def test_a_change_on_the_day_goes_to_the_desk(world: World) -> None:
    world.book(TUE)  # booked on Monday
    world.set_today(TUE)  # it is now Tuesday: the courier's run is planned
    out = world.book(WED)
    assert out == Outcome("handoff", "same_day_change")
    assert len(world.fake.posts()) == 1 and world.fake.next_attempt(AWB) == ("2026-12-22", "evening")


def test_a_change_to_today_goes_to_the_desk(world: World) -> None:
    world.book(WED)
    assert world.book(date(2026, 12, 21)) == Outcome("handoff", "same_day_change")
    assert len(world.fake.posts()) == 1


def test_a_first_booking_for_today_is_allowed(world: World) -> None:
    assert world.book(date(2026, 12, 21)).status == "succeeded"


def test_a_lost_response_during_the_change_still_books_it_once(world: World) -> None:
    world.book(TUE)
    world.fake.inject("reattempt", *["drop"] * 5)
    assert world.book(WED) == Outcome("succeeded", "reconciled")
    assert world.fake.applied(AWB) == 2 and world.fake.next_attempt(AWB) == ("2026-12-23", "evening")


# ------------------------------------------------------------------ verification


def test_a_booking_the_tms_acknowledged_but_does_not_show_is_not_claimed(world: World) -> None:
    world.fake.after_apply = lambda awb: world.fake.set_next_attempt(awb, "2026-12-24", "morning")
    out = world.book(TUE)
    assert out == Outcome("unknown", "next_attempt_mismatch")
    assert [(r.status, r.last_error_code) for r in rows(world)] == [("failed", "VERIFY_MISMATCH")]
    # nothing further is automatic on a shipment whose state we cannot trust
    world.fake.after_apply = None
    assert world.book(WED) == Outcome("handoff", "tms_state_unclear")
    assert len(world.fake.posts()) == 1


def test_if_the_shipment_cannot_be_read_back_it_is_not_called_done(world: World) -> None:
    world.fake.inject("shipment", *["timeout"] * 5)  # the write works, the read-back does not
    out = world.book(TUE)
    assert out == Outcome("unknown", "cannot_verify") and world.fake.applied(AWB) == 1
    assert world.restart().recover(CASE) == [Outcome("succeeded", "reconciled")]
    assert len(world.fake.posts()) == 1


# ------------------------------------------------------------------ rules and refusals


@pytest.mark.parametrize(
    ("today", "day", "slot", "reason"),
    [
        (date(2026, 12, 25), date(2026, 12, 27), "evening", "sunday"),
        (date(2026, 12, 21), date(2026, 12, 25), "evening", "out_of_window"),
        (date(2026, 12, 21), date(2026, 12, 20), "evening", "past"),
        (date(2026, 12, 21), date(2026, 12, 22), "night", "bad_slot"),
    ],
)
def test_rule_breaking_requests_are_stopped_before_anything_is_saved(
    world: World, today: date, day: date, slot: str, reason: str
) -> None:
    world.set_today(today)
    with pytest.raises(RuleViolation) as exc:
        world.book(day, slot)
    assert exc.value.reason == reason
    assert rows(world) == [] and world.fake.posts() == []


def test_a_booking_after_midnight_is_checked_against_the_new_ist_date(world: World) -> None:
    world.set_today(date(2026, 12, 22))  # the customer confirmed late; it is now Tuesday
    with pytest.raises(RuleViolation):
        world.book(date(2026, 12, 21))


def test_a_definite_no_from_the_tms_is_recorded_and_not_retried(world: World) -> None:
    world.fake.today = date(2026, 12, 20)  # the TMS's window is one day behind ours
    out = world.book(date(2026, 12, 24))
    assert out == Outcome("failed", "BAD_DATE")
    assert world.book(date(2026, 12, 24)) == Outcome("failed", "BAD_DATE", True)
    assert len(world.fake.posts()) == 1


# ------------------------------------------------------------------ the key itself


def test_the_key_is_deterministic_and_depends_on_everything_that_matters() -> None:
    p = {"date": "2026-12-22", "slot": "evening"}
    k = idempotency_key(NDR, "reattempt", 0, p)
    assert k == idempotency_key(NDR, "reattempt", 0, {"slot": "evening", "date": "2026-12-22"})
    assert len({
        k,
        idempotency_key("NDR2", "reattempt", 0, p),
        idempotency_key(NDR, "address", 0, p),
        idempotency_key(NDR, "reattempt", 1, p),
        idempotency_key(NDR, "reattempt", 0, {**p, "slot": "morning"}),
        idempotency_key(NDR, "reattempt", 0, {**p, "date": "2026-12-23"}),
    }) == 6  # fmt: skip


def test_the_note_is_not_part_of_the_key() -> None:
    import inspect

    assert "note" not in inspect.signature(idempotency_key).parameters


# ------------------------------------------------------------------ STOP


def _opt_out(w: World):  # type: ignore[no-untyped-def]
    from app.tms.writes import OptOutWriter

    return OptOutWriter(w.client, w.conn).opt_out(CASE, NDR, AWB)


def test_opt_out_is_written_once_and_verified(world: World) -> None:
    assert _opt_out(world) == Outcome("succeeded", "ok")
    assert world.fake.opt_outs(AWB) == 1 and world.fake.shipments[AWB]["opted_out"] is True
    assert _opt_out(world) == Outcome("succeeded", "replayed", True)
    assert len(world.fake.posts("optout")) == 1


def test_opt_out_survives_a_lost_response(world: World) -> None:
    world.fake.inject("optout", *["drop"] * 5)
    assert _opt_out(world) == Outcome("succeeded", "reconciled")
    assert world.fake.opt_outs(AWB) == 1


def test_opt_out_with_the_tms_down_stays_unsettled_then_recovers(world: World) -> None:
    from app.tms.writes import OptOutWriter

    world.fake.inject("optout", *["timeout"] * 5)
    world.fake.inject("shipment", *["timeout"] * 5)
    assert _opt_out(world).status == "unknown"
    assert [r.status for r in repo.for_case(world.conn, CASE, "opt_out")] == ["sent"]
    world.restart()
    assert OptOutWriter(world.client, world.conn).recover(CASE) == [Outcome("succeeded", "ok")]
    assert world.fake.opt_outs(AWB) == 1


def test_a_reschedule_after_opt_out_is_refused_by_the_tms_and_recorded(world: World) -> None:
    _opt_out(world)
    out = world.book(TUE)
    assert out == Outcome("failed", "OPTED_OUT") and world.fake.applied(AWB) == 0
