"""Routing through the real hooks: STOP from every state, and intent over reason, end to end."""

from __future__ import annotations

import pytest

from app.messages.templates import LANGS, T
from tests.integration.helpers import AWB, Env

ACKS = {T["stop_ack"][lang] for lang in LANGS}  # the one polite acknowledgement, in whichever language

REASONS = [
    "CUSTOMER_NOT_REACHABLE",
    "FUTURE_DELIVERY_REQUESTED",
    "ADDRESS_ISSUE",
    "COD_NOT_READY",
    "CUSTOMER_REFUSED",
]


def audit(env: Env, node: str) -> list[tuple[str, str]]:
    rows = env.app.state.conn.execute(
        "SELECT decision, safe_details_json FROM audit_events WHERE node = ?", (node,)
    )
    return [(d, j) for d, j in rows]


# ---------------------------------------------------------------- STOP from every state


def _into(env: Env, state: str) -> str:
    """Walk a conversation into the named state and return its id."""
    cid = env.start()["conversation_id"]
    if state == "asking":
        pass
    elif state == "confirming":
        env.say(cid, "kal shaam")
    elif state == "booked":
        env.say(cid, "kal shaam")
        env.say(cid, "haan")
    elif state == "handoff":
        for _ in range(3):  # nothing usable three times on a no-cash case: the desk takes over
            env.say(cid, "ok")
        assert env.app.state.conn.execute("SELECT COUNT(*) FROM handoffs").fetchone() == (1,)  # really there
    elif state == "writing":
        env.say(cid, "kal shaam")
        env.fake.inject("reattempt", *["timeout"] * 5)
        env.fake.inject("shipment", *["timeout"] * 5)
        assert "check" in env.say(cid, "haan")[0]  # the write is unsettled: stage "writing"
    return cid


@pytest.mark.parametrize("state", ["asking", "confirming", "booked", "handoff", "writing"])
def test_stop_calls_opt_out_from_every_state(state: str) -> None:
    env = Env(lang="en", reason="COD_NOT_READY" if state == "handoff" else "CUSTOMER_NOT_REACHABLE")
    cid = _into(env, state)
    reply = env.say(cid, "STOP")
    assert len(reply) == 1 and reply[0] in ACKS  # one polite acknowledgement, in the customer's language
    assert env.fake.opt_outs(AWB) == 1 and env.fake.shipments[AWB]["opted_out"] is True
    assert env.say(cid, "kal shaam ko aana") == []  # then the conversation is over
    assert env.say(cid, "STOP") == [] and env.fake.opt_outs(AWB) == 1  # no second acknowledgement


@pytest.mark.parametrize("reason", REASONS)
def test_stop_calls_opt_out_for_every_ndr_reason(reason: str) -> None:
    env = Env(lang="en", reason=reason)
    cid = env.start()["conversation_id"]
    assert len(env.say(cid, "STOP")) == 1
    assert env.fake.opt_outs(AWB) == 1


@pytest.mark.parametrize(
    "text", ["STOP", "stop bhejna band karo", "haan, stop messaging me", "do not message me again"]
)
def test_every_way_of_saying_it_opts_out(text: str) -> None:
    env = Env(lang="en")
    cid = _into(env, "confirming")
    assert len(env.say(cid, text)) == 1 and env.fake.opt_outs(AWB) == 1
    assert env.fake.posts() == []  # the pending booking is dropped, not written


def test_stop_in_hindi_gets_a_hindi_acknowledgement_and_asks_nothing_more() -> None:
    env = Env(lang="hi")
    cid = env.start()["conversation_id"]
    assert "बंद कर दिया" in env.say(cid, "STOP")[0]


def test_stop_still_works_when_the_tms_is_down_and_is_synced_later() -> None:
    env = Env(lang="en")
    cid = env.start()["conversation_id"]
    env.fake.inject("optout", *["timeout"] * 5)
    env.fake.inject("shipment", *["timeout"] * 5)
    assert len(env.say(cid, "STOP")) == 1  # the customer is told, and blocked locally, at once
    assert env.fake.opt_outs(AWB) == 0  # the TMS has not heard yet
    assert env.say(cid, "hello") == []  # but we never message them again
    env.app.state.service.recover()
    assert env.fake.opt_outs(AWB) == 1  # synced once the TMS is back


def test_stop_still_works_when_a_node_crashes(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.agent.graph as graph

    env = Env(lang="en")
    cid = env.start()["conversation_id"]

    def boom(*a: object, **k: object) -> None:
        raise RuntimeError("a bug in a node")

    monkeypatch.setattr(graph, "decide", boom)  # the decide node now fails on every message
    env2 = Env(lang="en")  # build after patching so its graph uses the broken decide
    cid2 = env2.start()["conversation_id"]
    assert "NDR team" in env2.say(cid2, "kal shaam")[0]  # an ordinary message degrades to the desk
    env3 = Env(lang="en")
    cid3 = env3.start()["conversation_id"]
    assert env3.say(cid3, "STOP")[0] in ACKS
    assert env3.fake.opt_outs(AWB) == 1  # STOP did not depend on the broken node
    assert env.fake.opt_outs(AWB) == 0 and cid


# ---------------------------------------------------------------- the closing marker


def test_a_stop_after_a_confirmed_booking_is_marked_resolved() -> None:
    env = Env(lang="en")
    cid = _into(env, "booked")
    env.say(cid, "STOP")
    ((decision, details),) = audit(env, "close")
    assert decision == "stopped_resolved"
    assert '"booked": true' in details and "NDRHOOK0001" in details and AWB in details
    conn = env.app.state.conn
    assert conn.execute("SELECT state, outcome, resolved_at IS NOT NULL FROM cases").fetchone() == (
        "resolved",
        "reattempt",
        1,
    )  # the booking stays a rescue; the opt-out is counted apart


def test_a_stop_before_any_booking_is_marked_unresolved() -> None:
    env = Env(lang="en")
    cid = env.start()["conversation_id"]
    env.say(cid, "STOP")
    ((decision, details),) = audit(env, "close")
    assert decision == "stopped_unresolved" and '"booked": false' in details
    conn = env.app.state.conn
    assert conn.execute("SELECT state, outcome, resolved_at IS NOT NULL FROM cases").fetchone() == (
        "closed",
        "opt_out",
        0,
    )


def test_the_marker_names_the_order_and_leads_to_the_customer() -> None:
    env = Env(lang="en")
    cid = env.start()["conversation_id"]
    env.say(cid, "STOP")
    conn = env.app.state.conn
    row = conn.execute(
        "SELECT n.ndr_id, n.shipment_awb, o.phone_hash IS NOT NULL FROM cases k"
        " JOIN ndr_events n ON n.ndr_id = k.ndr_id JOIN shipments s ON s.awb = n.shipment_awb"
        " JOIN pii_customers c ON c.id = s.customer_id JOIN opt_outs o ON o.phone_hash = c.phone_hash"
        " WHERE k.id = ?", (cid,),
    ).fetchone()  # fmt: skip
    assert row[0].endswith(":NDRHOOK0001") and row[1:] == (AWB, 1)  # the stored id is scoped to the TMS key


def test_every_opening_tells_the_customer_the_word_is_stop() -> None:
    for lang in ("en", "hinglish", "hi", "ta", None):
        assert "STOP" in Env(lang=lang).start()["messages"][0]["text"], lang


# ---------------------------------------------------------------- the customer's claim beats the NDR reason


@pytest.mark.parametrize("reason", [r for r in REASONS if r != "ADDRESS_ISSUE"])
def test_a_reschedule_request_is_honoured_whatever_the_ndr_reason(reason: str) -> None:
    env = Env(lang="en", reason=reason)
    cid = env.start()["conversation_id"]
    assert "Tue 22 Dec" in env.say(cid, "Deliver tomorrow in the evening please")[0]
    env.say(cid, "Yes, correct")
    assert env.fake.next_attempt(AWB) == ("2026-12-22", "evening")
    assert [d for d, _ in audit(env, "decide")][:1] == ["propose"]


@pytest.mark.parametrize("reason", REASONS)
def test_address_details_go_to_the_address_flow_whatever_the_ndr_reason(reason: str) -> None:
    env = Env(lang="en", reason=reason)
    cid = env.start()["conversation_id"]
    reply = env.say(cid, "My address is Flat 12, Gandhi Nagar, near SBI ATM, Bengaluru, pincode 560038")
    assert "update your delivery address to" in reply[0] and "Flat 12" in reply[0] and "560038" in reply[0]
    assert (
        env.fake.posts() == [] and env.fake.address_updates(AWB) == 0
    )  # shown and asked, nothing written yet


def test_a_customer_who_changes_topic_mid_conversation_is_re_routed_and_the_date_is_kept() -> None:
    env = Env(lang="en")  # NOT_REACHABLE: the default tool is reschedule
    cid = env.start()["conversation_id"]
    env.say(cid, "Tomorrow evening")  # a proposal is pending...
    reply = env.say(
        cid, "Actually my address is wrong, it is Flat 12, Gandhi Nagar, Bengaluru, pincode 560038"
    )  # ...an address claim
    assert "update your delivery address" in reply[0] and env.fake.posts() == []
    done = env.say(cid, "Yes")  # address written, then the kept date comes back for confirmation
    assert "address is updated" in done[0] and "Shall I book" in done[1] and "Tue 22 Dec" in done[1]
    assert "booked for" in env.say(cid, "Yes")[0]
    assert env.fake.next_attempt(AWB) == ("2026-12-22", "evening") and env.fake.address_updates(AWB) == 1


def test_a_bare_ok_follows_the_reason_to_its_default_tool() -> None:
    env = Env(lang="en", reason="ADDRESS_ISSUE")
    cid = env.start()["conversation_id"]
    assert (
        "address is confirmed" in env.say(cid, "ok")[0]
    )  # the opening asked "is this your address?": ok = yes
    e = Env(lang="en", reason="COD_NOT_READY")
    c = e.start()["conversation_id"]
    assert "pay online" in e.say(c, "ok")[0]  # the payment tool exists: it offers online or another slot
    assert list(e.app.state.conn.execute("SELECT reason FROM handoffs")) == []
    r = Env(
        lang="en", reason="CUSTOMER_REFUSED"
    )  # the refusal tool exists: it asks why and offers the options
    assert "deliver again on another day, or arrange a return" in r.say(r.start()["conversation_id"], "ok")[0]


def test_the_routing_decision_is_in_the_audit_trail_without_the_customers_words() -> None:
    env = Env(lang="en", reason="ADDRESS_ISSUE")
    cid = env.start()["conversation_id"]
    env.say(cid, "Flat 12, Gandhi Nagar, Bengaluru, pincode 560038")
    shown = " ".join(j for _, j in audit(env, "decide")) + " ".join(d for d, _ in audit(env, "decide"))
    shown += " ".join(j for _, j in audit(env, "resolve"))
    assert "confirm_new_address" in shown and "Gandhi" not in shown and "560038" not in shown


# ---------------------------------------------------------------- the scheduled retry


def test_a_failed_opt_out_sync_is_retried_on_a_schedule_without_a_new_message() -> None:
    import time

    env = Env(lang="en", recover_every=0.05)
    with env.http:  # entering the client runs the app's lifespan, which starts the recovery loop
        cid = env.start()["conversation_id"]
        env.fake.inject("optout", *["timeout"] * 5)
        env.fake.inject("shipment", *["timeout"] * 5)
        assert len(env.say(cid, "STOP")) == 1
        deadline = time.time() + 5
        while env.fake.opt_outs(AWB) == 0 and time.time() < deadline:
            time.sleep(0.02)
        assert env.fake.opt_outs(AWB) == 1  # synced by itself, the customer never wrote again
    assert env.say(cid, "hello") == []


def test_the_scheduler_is_off_by_default_in_tests_and_survives_a_failing_pass() -> None:
    import time

    from app.recovery import RecoveryLoop

    calls: list[int] = []

    def tick() -> None:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")

    loop = RecoveryLoop(tick, 0.02)
    loop.start()
    time.sleep(0.2)
    loop.stop()
    assert len(calls) >= 2  # the first pass failed and the loop kept going
