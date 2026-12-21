"""The TMS client: retries, Retry-After, rate limit, pagination, and what it never logs."""

from __future__ import annotations

import logging
from collections import Counter
from datetime import date

import pytest

from app.agent.ports import PincodeStatus
from app.tms.client import HttpTmsClient
from app.tms.errors import (
    TmsAuthError,
    TmsNotFound,
    TmsOutcomeUnknown,
    TmsRejected,
    TmsUnavailable,
)
from app.tms.models import Request
from tests.conftest import AWB, KEY, NDR, World, make_client
from tests.fake_tms import FakeClock, FakeTms


def test_pagination_follows_next_page_to_the_end(world: World) -> None:
    for i in range(120):
        world.fake.add_ndr(f"AWB{i}", f"NDR{i}")
    got = list(world.client.list_ndr(per_page=50))
    assert len(got) == 121  # 120 plus the fixture's own
    pages = [r for r in world.fake.requests if r.route == "ndr"]
    assert len(pages) == 3


def test_get_ndr_by_awb_and_missing(world: World) -> None:
    ndr = world.client.get_ndr(AWB)
    assert ndr is not None and ndr.ndr_id == NDR and ndr.item_names == ("Kurta",)
    assert world.client.get_ndr("NOPE") is None


def test_ndr_repr_hides_the_personal_parts(world: World) -> None:
    shown = repr(world.client.get_ndr(AWB))
    for secret in ("Test Person", "9000000000", "Civil Lines", "400013", "Phone switched off"):
        assert secret not in shown


def test_5xx_is_retried_with_exponential_backoff(world: World) -> None:
    world.fake.inject("shipment", "500", "timeout", None)
    assert world.client.get_shipment(AWB).awb == AWB
    assert world.clock.sleeps == [0.5, 1.0]


def test_429_honours_retry_after(world: World) -> None:
    world.fake.inject("shipment", "429:7", None)
    world.client.get_shipment(AWB)
    assert world.clock.sleeps == [7.0]


def test_a_read_that_never_works_is_unavailable(world: World) -> None:
    world.fake.inject("shipment", *["500"] * 5)
    with pytest.raises(TmsUnavailable):
        world.client.get_shipment(AWB)
    assert len([r for r in world.fake.requests if r.route == "shipment"]) == 5


def test_a_write_that_never_answers_is_outcome_unknown_not_failure(world: World) -> None:
    world.fake.inject("reattempt", *["500"] * 5)
    with pytest.raises(TmsOutcomeUnknown):
        world.client.reattempt(AWB, date(2026, 12, 22), "evening", idempotency_key="k1", note="n")


def test_definite_answers_are_not_retried(world: World) -> None:
    with pytest.raises(TmsRejected) as bad:
        world.client.reattempt(AWB, date(2026, 12, 30), "evening", idempotency_key="k", note="n")
    assert bad.value.code == "BAD_DATE" and len(world.fake.posts()) == 1
    with pytest.raises(TmsNotFound):
        world.client.get_shipment("NOPE")
    wrong = HttpTmsClient(world.fake, "wrong-key", sleep=world.clock.sleep)
    with pytest.raises(TmsAuthError):
        wrong.get_shipment(AWB)


def test_every_retry_of_a_write_carries_the_same_key(world: World) -> None:
    world.fake.inject("reattempt", "drop", "500_after", "timeout", None)
    world.client.reattempt(AWB, date(2026, 12, 22), "evening", idempotency_key="the-key", note="n")
    keys = [r.idem_key for r in world.fake.posts()]
    assert keys == ["the-key"] * 4
    assert world.fake.applied(AWB) == 1  # the TMS replayed the key: booked once


def test_rate_limit_never_exceeds_30_in_any_minute() -> None:
    clock = FakeClock()
    fake = FakeTms(today=date(2026, 12, 21), clock=clock, api_key=KEY)
    fake.add_shipment(AWB)
    client = make_client(fake, clock)
    for _ in range(75):
        client.get_shipment(AWB)
    times = [r.at for r in fake.requests]
    for i, t in enumerate(times):
        assert len([x for x in times[i:] if x < t + 60]) <= 30
    assert clock.sleeps  # it did have to wait


def test_pincode_states(world: World) -> None:
    assert world.client.check("560038") is PincodeStatus.SERVICEABLE
    assert world.client.check("999999") is PincodeStatus.NOT_SERVICEABLE
    assert world.client.check("40002") is PincodeStatus.NOT_SERVICEABLE  # five digits: not valid
    world.fake.inject("pincode", *["500"] * 5)
    assert world.client.check("560038") is PincodeStatus.UNKNOWN  # an unreachable TMS is not a "no"


def test_the_api_key_is_never_logged_or_shown(world: World, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    world.fake.inject("shipment", "500", "timeout", None)
    world.client.get_shipment(AWB)
    with pytest.raises(TmsRejected):
        world.client.reattempt(AWB, date(2026, 12, 30), "evening", idempotency_key="k", note="n")
    assert KEY not in caplog.text
    assert KEY not in repr(world.client)
    assert KEY not in repr(Request("GET", "/x", {"Authorization": f"Bearer {KEY}"}))


def test_log_lines_say_what_happened_without_personal_data(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="ndr.tms")
    world.client.get_ndr(AWB)
    lines = Counter(r.getMessage().split(" ->")[0] for r in caplog.records)
    assert lines  # something was logged
    for secret in ("Test Person", "9000000000", "Civil Lines"):
        assert secret not in caplog.text
