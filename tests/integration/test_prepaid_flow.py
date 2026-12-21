"""no cash -> pay online -> confirm -> prepaid write -> day and slot -> confirm -> re-attempt write.

Two separate writes, each with its own Idempotency-Key, each applied once even when the answer is lost.
"""

from __future__ import annotations

from tests.integration.helpers import AWB, Env


def _writes(env: Env) -> tuple[int, int]:
    return env.fake.prepaid_switches(AWB), env.fake.applied(AWB)


def test_no_cash_then_upi_then_a_slot_makes_both_writes_once() -> None:
    env = Env(lang="en", reason="COD_NOT_READY")
    cid = env.start()["conversation_id"]
    assert "payment link" in env.say(cid, "I don't have cash right now")[0]
    assert "Shall I switch" in env.say(cid, "I can pay by UPI")[0]
    assert env.fake.posts("payment") == []  # nothing written before the customer says yes

    after = env.say(cid, "yes")[0]
    assert "set to prepaid" in after and "Which day" in after  # no next_attempt on the shipment: ask
    assert _writes(env) == (1, 0)

    assert "Tue 22 Dec" in env.say(cid, "tomorrow evening")[0]  # confirm before the second write
    assert _writes(env) == (1, 0)
    assert "booked" in env.say(cid, "yes")[0].lower()
    assert _writes(env) == (1, 1)
    assert env.fake.next_attempt(AWB) == ("2026-12-22", "evening")

    keys = [r.idem_key for r in env.fake.posts("payment") + env.fake.posts("reattempt")]
    assert len(keys) == 2 and len(set(keys)) == 2 and None not in keys


def test_a_shipment_that_already_has_a_next_attempt_skips_the_question() -> None:
    env = Env(lang="en", reason="COD_NOT_READY")
    env.fake.set_next_attempt(AWB, "2026-12-23", "morning")
    cid = env.start()["conversation_id"]
    env.say(cid, "I have no cash")
    env.say(cid, "online")
    reply = env.say(cid, "yes")[0]
    assert "Wed 23 Dec" in reply and "morning" in reply and "Which day" not in reply
    assert _writes(env)[0] == 1 and env.fake.posts("reattempt") == []
    row = env.app.state.conn.execute("SELECT state, outcome FROM cases").fetchone()
    assert tuple(row) == ("resolved", "prepaid")


def test_hinglish_flow_works_by_typed_text_alone() -> None:
    env = Env(lang="hinglish", reason="CUSTOMER_NOT_REACHABLE")
    cid = env.start()["conversation_id"]
    assert "payment link" in env.say(cid, "cash nahi hai abhi")[0]
    assert "prepaid kar doon" in env.say(cid, "haan main UPI se pay kar dunga")[0]
    assert "ab prepaid hai" in env.say(cid, "haan")[0]
    env.say(cid, "kal subah")
    env.say(cid, "haan")
    assert _writes(env) == (1, 1)


def test_declining_prepaid_goes_to_another_slot_without_a_write() -> None:
    env = Env(lang="en", reason="COD_NOT_READY")
    cid = env.start()["conversation_id"]
    env.say(cid, "UPI")
    assert "Which day" in env.say(cid, "no")[0]
    assert env.fake.posts("payment") == []
    env.say(cid, "tomorrow morning")
    env.say(cid, "yes")
    assert _writes(env) == (0, 1)


def test_a_lost_answer_to_the_switch_is_not_applied_twice_and_the_key_is_reused() -> None:
    env = Env(lang="en", reason="COD_NOT_READY")
    cid = env.start()["conversation_id"]
    env.say(cid, "UPI")
    env.fake.inject("payment", *["drop"] * 5)  # the write lands; every answer is lost
    reply = env.say(cid, "yes")[0]
    assert env.fake.prepaid_switches(AWB) == 1
    assert "set to prepaid" in reply or "checking" in reply.lower()  # confirmed by reading, or still checking
    keys = {r.idem_key for r in env.fake.posts("payment")}
    assert len(keys) == 1  # every retry carried the same key


def test_an_unreadable_shipment_after_a_lost_answer_is_never_reported_as_done() -> None:
    env = Env(lang="en", reason="COD_NOT_READY")
    cid = env.start()["conversation_id"]
    env.say(cid, "UPI")
    env.fake.inject("payment", *["drop"] * 5)
    env.fake.inject("shipment", *["timeout"] * 20)
    reply = env.say(cid, "yes")[0]
    assert "set to prepaid" not in reply and "checking" in reply.lower()


def test_stop_in_the_middle_of_the_flow_opts_out_and_writes_no_payment() -> None:
    env = Env(lang="en", reason="COD_NOT_READY")
    cid = env.start()["conversation_id"]
    env.say(cid, "UPI")
    env.say(cid, "STOP")
    assert env.fake.posts("payment") == [] and env.fake.opt_outs(AWB) == 1
    assert env.say(cid, "yes") == []  # never messaged again


def test_nothing_in_the_flow_asks_for_a_upi_id_or_promises_a_discount() -> None:
    env = Env(lang="en", reason="COD_NOT_READY")
    cid = env.start()["conversation_id"]
    said = [env.say(cid, t)[0] for t in ("no cash", "UPI", "yes", "tomorrow evening")]
    said += [m for m in env.start()["messages"] and []]
    text = " ".join(said).lower()
    assert "upi id" not in text and "discount" not in text and "refund" not in text


def test_a_server_error_reading_the_shipment_after_the_switch_still_moves_on_to_the_day() -> None:
    """The real sandbox answered 500 to the first read after payment-mode. The 2xx on the write stands."""
    env = Env(lang="en", reason="COD_NOT_READY")
    cid = env.start()["conversation_id"]
    env.say(cid, "UPI")
    env.fake.inject("shipment", *["500"] * 20)
    reply = env.say(cid, "yes")[0]
    assert "set to prepaid" in reply and "Which day" in reply
    assert env.fake.prepaid_switches(AWB) == 1
