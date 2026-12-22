"""The eval hooks keep cases, local writes and opt-outs apart per TMS key (stored as a hash, never the key),
and starting an AWB again always gets an opening unless that key's customer opted out."""

from __future__ import annotations

from tests.conftest import KEY
from tests.integration.helpers import Env

OTHER = "another-testers-key"


def _two_keys(**kw: str) -> Env:
    env = Env(lang="en", **kw)
    env.fake.also_accept(OTHER)
    return env


def test_starting_the_same_awb_again_returns_an_opening_whatever_happened_before() -> None:
    env = Env(lang="en")
    first = env.start()
    env.say(first["conversation_id"], "tomorrow evening")
    env.say(first["conversation_id"], "yes")  # booked
    again = env.start()
    assert again["messages"] and "delivery team" in again["messages"][0]["text"]
    cid = again["conversation_id"]
    assert "Shall I book" in env.say(cid, "day after tomorrow morning")[0]  # a usable fresh conversation


def test_starting_again_after_a_handoff_still_returns_an_opening() -> None:
    env = Env(lang="en")
    cid = env.start()["conversation_id"]
    for _ in range(3):
        env.say(cid, "blah")
    assert env.start()["messages"]


def test_an_opted_out_customer_gets_no_opening_when_the_same_key_starts_again() -> None:
    env = Env(lang="en")
    cid = env.start()["conversation_id"]
    env.say(cid, "STOP")
    assert env.start()["messages"] == []


def test_two_keys_get_two_separate_cases_for_the_same_awb() -> None:
    env = _two_keys()
    a = env.start(key=KEY)["conversation_id"]
    b = env.start(key=OTHER)["conversation_id"]
    assert a != b
    env.say(a, "tomorrow evening")
    env.say(a, "yes")
    assert "Shall I book" in env.say(b, "tomorrow morning")[0]  # B did not inherit A's booking
    ndrs = {r[0] for r in env.app.state.conn.execute("SELECT ndr_id FROM cases")}
    assert len(ndrs) == 2


def test_one_keys_opt_out_does_not_silence_another_key() -> None:
    env = _two_keys()
    a = env.start(key=KEY)["conversation_id"]
    # the TMS never hears the STOP, so only our local table holds it (the fake shares one shipment between
    # keys, which a real tenant split would not)
    env.fake.inject("optout", *["timeout"] * 60)
    env.fake.inject("shipment", *["timeout"] * 60)
    env.say(a, "STOP")
    assert env.start(key=KEY)["messages"] == []  # still opted out for that key
    other = env.start(key=OTHER)
    assert other["messages"], "another tester's STOP must not block this key"
    assert env.say(other["conversation_id"], "tomorrow evening")


def test_local_writes_are_kept_apart_per_key() -> None:
    env = _two_keys()
    a = env.start(key=KEY)["conversation_id"]
    b = env.start(key=OTHER)["conversation_id"]
    env.say(a, "tomorrow evening")
    env.say(a, "yes")
    env.say(b, "tomorrow evening")
    env.say(b, "yes")
    rows = env.app.state.conn.execute("SELECT case_id, idempotency_key FROM tms_writes").fetchall()
    assert len(rows) == 2 and len({r[0] for r in rows}) == 2 and len({r[1] for r in rows}) == 2


def test_the_key_is_never_stored() -> None:
    env = Env(lang="en")
    cid = env.start()["conversation_id"]
    env.say(cid, "tomorrow evening")
    env.say(cid, "yes")
    dump = "\n".join(env.app.state.conn.iterdump())
    assert KEY not in dump
