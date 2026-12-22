"""The address writer: checked before sending, written once, read back, and never double-written."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from app.db import conversations as db
from app.db import tms_writes as repo
from app.tms.address_writes import AddressWriter
from app.tms.writes import Outcome
from tests.conftest import AWB, CASE, NDR, World

NOW = datetime(2026, 12, 21, 6, 0, tzinfo=UTC)
NEW = {
    "line1": "Flat 302, Shanti Apartments, Sector 21",
    "landmark": "SBI ATM",
    "city": "Bengaluru",
    "pincode": "560038",
}


class Crash(BaseException):
    pass


def setup_addresses(w: World, **overrides: str | None) -> str:
    w.conn.execute(
        "INSERT INTO pii_addresses (id, shipment_awb, version, source, line1, city, pincode, created_at)"
        " VALUES ('file1', ?, 1, 'tms', '108, Civil Lines', 'Mumbai', '400013', 't')",
        (AWB,),
    )
    return db.save_typed_address(w.conn, AWB, {**NEW, **overrides}, NOW).id


def writer(w: World) -> AddressWriter:
    return AddressWriter(w.client, w.conn, now=lambda: NOW)


def rows(w: World) -> list[repo.WriteRow]:
    return repo.for_case(w.conn, CASE, "address")


def test_a_confirmed_address_is_written_once_and_read_back(world: World) -> None:
    aid = setup_addresses(world)
    out = writer(world).update(CASE, NDR, AWB, aid)
    assert out == Outcome("succeeded", "ok")
    assert world.fake.address(AWB) == NEW and world.fake.address_updates(AWB) == 1
    assert db.address_by_id(world.conn, aid).confirmed  # the typed version is now the confirmed one


def test_the_pincode_is_checked_with_the_tms_before_anything_is_sent(world: World) -> None:
    aid = setup_addresses(world, pincode="999999")  # well-formed but not served
    out = writer(world).update(CASE, NDR, AWB, aid)
    assert out == Outcome("failed", "NOT_SERVICEABLE")
    assert world.fake.posts("address") == []  # we never even tried the write


def test_when_the_tms_cannot_check_the_pincode_nothing_is_sent_and_nothing_is_guessed(world: World) -> None:
    aid = setup_addresses(world)
    world.fake.inject("pincode", *["500"] * 5)
    out = writer(world).update(CASE, NDR, AWB, aid)
    assert out == Outcome("unknown", "pincode_unverified")
    assert world.fake.posts("address") == [] and [r.status for r in rows(world)] == ["pending"]
    assert writer(world).recover(CASE) == [
        Outcome("succeeded", "ok")
    ]  # and it completes once the TMS answers


def test_an_acknowledged_write_that_the_shipment_does_not_show_is_not_claimed(world: World) -> None:
    aid = setup_addresses(world)

    def someone_else_changes_it(awb: str) -> None:
        world.fake.shipments[awb]["address"] = {**NEW, "pincode": "560001"}

    world.fake.after_apply = someone_else_changes_it
    out = writer(world).update(CASE, NDR, AWB, aid)
    assert out == Outcome("unknown", "address_mismatch")
    assert [(r.status, r.last_error_code) for r in rows(world)] == [("failed", "VERIFY_MISMATCH")]
    world.fake.after_apply = None
    assert writer(world).update(CASE, NDR, AWB, aid).reason == "tms_state_unclear"  # desk, no blind retry


def test_a_lost_response_is_settled_by_comparing_the_address_and_writes_once(world: World) -> None:
    aid = setup_addresses(world)
    world.fake.inject("address", *["drop"] * 5)
    assert writer(world).update(CASE, NDR, AWB, aid) == Outcome("succeeded", "reconciled")
    assert (
        world.fake.address_updates(AWB) == 1 and len({r.idem_key for r in world.fake.posts("address")}) == 1
    )


def test_a_crash_after_the_tms_applied_it_does_not_write_again(world: World) -> None:
    aid = setup_addresses(world)

    def die(awb: str) -> None:
        raise Crash

    world.fake.after_apply = die
    with pytest.raises(Crash):
        writer(world).update(CASE, NDR, AWB, aid)
    world.fake.after_apply = None
    assert [r.status for r in rows(world)] == ["sent"]
    assert writer(world).recover(CASE) == [Outcome("succeeded", "reconciled")]
    assert len(world.fake.posts("address")) == 1 and world.fake.address_updates(AWB) == 1


def test_a_repeated_confirmation_is_a_replay_and_a_second_change_goes_to_the_desk(world: World) -> None:
    aid = setup_addresses(world)
    writer(world).update(CASE, NDR, AWB, aid)
    assert writer(world).update(CASE, NDR, AWB, aid) == Outcome("succeeded", "replayed", True)
    other = db.save_typed_address(world.conn, AWB, {**NEW, "line1": "Flat 9, Lane 4"}, NOW).id
    assert writer(world).update(CASE, NDR, AWB, other) == Outcome("handoff", "address_change_limit")
    assert world.fake.address_updates(AWB) == 1


def test_a_definite_refusal_is_recorded_and_not_retried(world: World) -> None:
    aid = setup_addresses(world, line1=None)  # the file line1 is used, so make the TMS see an empty one
    world.conn.execute("UPDATE pii_addresses SET line1 = '' WHERE source = 'tms'")
    out = writer(world).update(CASE, NDR, AWB, aid)
    assert out == Outcome("failed", "BAD_ADDRESS") and len(world.fake.posts("address")) == 1


def test_the_saved_payload_holds_no_address(world: World) -> None:
    aid = setup_addresses(world)
    writer(world).update(CASE, NDR, AWB, aid)
    (payload,) = [r.payload for r in rows(world)]
    assert set(payload) == {"awb", "address_id", "change_no"} and "Shanti" not in json.dumps(payload)
