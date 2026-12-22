"""A TMS write that was left unsure is settled per case, with that case's own client, and the
conversation learns the result even when the customer says nothing (the background loop)."""

from __future__ import annotations

from datetime import date
from typing import Any

from app.agent.decide import Booked
from tests.fakes import FakeClassifier
from tests.integration.helpers import AWB, Env

AWB2, NDR2 = "DLVHOOK0002", "NDRHOOK0002"
DOWN = ["timeout"] * 5


def _conv(env: Env, cid: str) -> Any:
    return env.app.state.service._rt.conversations[cid]


def _case(env: Env, cid: str) -> tuple[str, str | None]:
    row = env.app.state.conn.execute("SELECT state, outcome FROM cases WHERE id = ?", (cid,)).fetchone()
    return row[0], row[1]


def _tms_back(env: Env) -> None:
    for q in env.fake._faults.values():
        q.clear()


def _second_case(env: Env) -> str:
    env.fake.add_shipment(AWB2)
    env.fake.add_ndr(AWB2, NDR2)
    env.fake.ndrs[1]["customer"]["phone"] = "9111111111"
    return env.start(AWB2)["conversation_id"]


# ------------------------------------------------------------------ 1: scoped to one case


def test_another_cases_settled_write_never_marks_this_conversation_booked() -> None:
    env = Env(lang="en")
    a = env.start()["conversation_id"]
    env.say(a, "tomorrow evening")
    env.fake.inject("reattempt", *DOWN)
    env.fake.inject("shipment", *DOWN)
    assert "checking" in env.say(a, "yes")[0]  # case A: a write that may or may not have landed
    _tms_back(env)
    b = _second_case(env)
    conv_b = _conv(env, b)
    conv_b.stage, conv_b.pending = "writing", Booked(date(2026, 12, 22), "evening")  # B has no write at all
    reply = env.say(b, "ok")
    assert not any(w in reply[0].lower() for w in ("booked", "done")) if reply else True
    assert _case(env, b)[1] != "reattempt" and conv_b.booked is None


def test_recover_touches_only_the_named_case(world: Any) -> None:
    from app.db import tms_writes as repo

    world.conn.execute("INSERT INTO ndr_events VALUES ('NDR-2', 'DLVTEST0001', 'R', NULL, 1, 't', 't')")
    world.conn.execute(
        "INSERT INTO cases (id, ndr_id, state, created_at) VALUES ('case-2', 'NDR-2', 'confirming', 't')"
    )
    payload = {"awb": "DLVTEST0001", "date": "2026-12-22", "slot": "evening", "change_no": 0}
    repo.insert_pending(world.conn, "case-1", "reattempt", "k-1", payload)
    repo.insert_pending(world.conn, "case-2", "reattempt", "k-2", payload)
    outs = world.writer.recover("case-1")
    assert len(outs) == 1
    assert repo.get(world.conn, "k-2").status == "pending"  # the other case's row was not touched


# ------------------------------------------------------------------ 2: the loop updates the conversation


def test_background_settle_of_a_booking_marks_the_conversation_booked() -> None:
    env = Env(lang="en")
    cid = env.start()["conversation_id"]
    env.say(cid, "tomorrow evening")
    env.fake.inject("reattempt", *DOWN)
    env.fake.inject("shipment", *DOWN)
    assert "checking" in env.say(cid, "yes")[0]
    _tms_back(env)
    env.app.state.service.recover()  # the background pass, no customer message
    assert _conv(env, cid).stage == "booked" and _case(env, cid) == ("resolved", "reattempt")
    assert "checking" not in env.say(cid, "thanks")[0].lower()
    assert env.fake.applied(AWB) == 1


def test_background_settle_of_an_address_update_ends_the_checking_state() -> None:
    env = Env(lang="en", reason="ADDRESS_ISSUE")
    cid = env.start()["conversation_id"]
    env.say(cid, "No")
    env.say(cid, "Flat 302, Shanti Apartments, Sector 21, Bengaluru, pincode 560038")
    env.fake.inject("address", *DOWN)
    env.fake.inject("shipment", *DOWN)
    assert "checking" in env.say(cid, "Yes")[0]
    _tms_back(env)
    env.app.state.service.recover()
    assert _conv(env, cid).addr_stage == "done" and _conv(env, cid).address_ok
    assert "checking" not in env.say(cid, "tomorrow evening")[0].lower()
    assert env.fake.address_updates(AWB) == 1


def test_background_settle_of_a_return_marks_the_case_returned() -> None:
    env = Env(lang="en", reason="CUSTOMER_REFUSED", classifier=FakeClassifier({"dont want": "refusal"}))
    cid = env.start()["conversation_id"]
    env.say(cid, "I dont want it")
    env.fake.inject("rto", *DOWN)
    env.fake.inject("shipment", *DOWN)
    assert "checking" in env.say(cid, "yes")[0]
    _tms_back(env)
    env.app.state.service.recover()
    assert _conv(env, cid).stage == "rto_done" and _case(env, cid) == ("resolved", "rto")
    assert env.fake.rtos(AWB) == 1


def test_background_settle_of_the_prepaid_switch_lets_the_conversation_go_on() -> None:
    env = Env(lang="en", reason="COD_NOT_READY")
    cid = env.start()["conversation_id"]
    env.say(cid, "UPI")
    env.fake.inject("payment", *DOWN)
    env.fake.inject("shipment", *DOWN)
    assert "checking" in env.say(cid, "yes")[0]
    _tms_back(env)
    env.app.state.service.recover()
    c = _conv(env, cid)
    assert c.prepaid_done and c.pay_stage == "none"
    assert "Shall I book" in env.say(cid, "tomorrow evening")[0]
    assert env.fake.prepaid_switches(AWB) == 1
