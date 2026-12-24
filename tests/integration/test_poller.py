"""The poller: reads open NDRs (paginated) with a TMS key from the environment, starts each case once, off by
default, capped per run, inside the 30-a-minute limit. The eval hooks behave exactly as before."""

from __future__ import annotations

import logging

import pytest

from app.config import Settings
from app.main import create_app
from app.poller import Poller
from tests.conftest import KEY
from tests.integration.helpers import AWB, Env


def open_ndrs(e: Env, n: int, start: int = 2) -> list[str]:
    awbs = []
    for i in range(start, start + n):
        awb = f"DLVPOLL{i:04d}"
        e.fake.add_shipment(awb)
        e.fake.add_ndr(awb, f"NDRPOLL{i:04d}", reason_code="CUSTOMER_NOT_REACHABLE")
        awbs.append(awb)
    return awbs


def poller(e: Env, cap: int = 20) -> Poller:
    return Poller(e.app.state.service, KEY, max_per_run=cap)


def cases(e: Env) -> int:
    return int(e.app.state.conn.execute("SELECT COUNT(*) FROM cases").fetchone()[0])


# ------------------------------------------------------------------ off by default, key from the environment


def test_it_is_off_by_default_and_a_missing_key_is_a_startup_error(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings().poller_enabled is False
    e = Env(lang="en")
    assert e.app.state.poller is None  # nothing runs, nothing is read
    monkeypatch.delenv("TMS_API_KEY", raising=False)
    with pytest.raises(ValueError, match="TMS_API_KEY"):
        create_app(Settings(poller_enabled=True, phone_hash_key="k"))


def test_settings_read_the_poller_options_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for k, v in (("POLLER_ENABLED", "true"), ("TMS_API_KEY", "k-secret"), ("POLLER_MAX_PER_RUN", "7"),
                 ("POLLER_INTERVAL_SECONDS", "90")):  # fmt: skip
        monkeypatch.setenv(k, v)
    s = Settings.from_env()
    assert s.poller_enabled and s.poller_max_per_run == 7 and s.poller_interval_seconds == 90
    assert "k-secret" not in repr(s)  # the key is never shown


# ------------------------------------------------------------------ starting each case once


def test_each_open_ndr_is_started_once_and_never_again() -> None:
    e = Env(lang="en")
    open_ndrs(e, 3)
    p = poller(e)
    first = p.run_once()
    assert (first.listed, first.started) == (4, 3 + 1)  # the hook fixture's own NDR is open too
    assert cases(e) == 4
    second = p.run_once()
    assert (second.started, second.already_started) == (0, 4) and cases(e) == 4
    texts = e.app.state.conn.execute("SELECT COUNT(*) FROM messages WHERE sender = 'agent'").fetchone()[0]
    assert texts == 4  # one opening per case, not two
    assert e.fake.posts() == []  # starting a case writes nothing to the TMS


def test_a_run_is_capped_and_the_rest_wait_for_the_next_run() -> None:
    e = Env(lang="en")
    open_ndrs(e, 24)  # 25 open NDRs with the fixture's
    p = poller(e, cap=10)
    results = [p.run_once() for _ in range(3)]
    assert [r.started for r in results] == [10, 10, 5]
    assert results[0].capped is True and results[2].capped is False
    assert cases(e) == 25


def test_it_walks_every_page_of_the_list() -> None:
    e = Env(lang="en")
    open_ndrs(e, 59)  # 60 open: two pages of 50
    r = poller(e, cap=25).run_once()
    assert r.started == 25 and r.pages >= 1
    r2 = poller(e, cap=25)
    for _ in range(3):
        r2.run_once()
    assert cases(e) == 60  # the second page was reached once the first was done


def test_a_run_stays_inside_thirty_requests_a_minute() -> None:
    e = Env(lang="en")
    open_ndrs(e, 40)
    before = len(e.fake.requests)
    r = poller(e, cap=20).run_once()
    used = len(e.fake.requests) - before
    assert r.started == 20 and used <= 30  # one page of the list and one shipment read per started case
    limiter = e.app.state.service._limiters[KEY]
    assert len(limiter._stamps) == used  # every request went through the shared per-key limiter


def test_an_opted_out_shipment_is_closed_and_not_messaged() -> None:
    e = Env(lang="en")
    (awb,) = open_ndrs(e, 1)
    e.fake.shipments[awb]["opted_out"] = True
    r = poller(e).run_once()
    assert r.started == 2 and cases(e) == 2  # the case exists (so it is not tried again)...
    state = e.app.state.conn.execute(
        "SELECT k.state, k.outcome FROM cases k JOIN ndr_events n ON n.ndr_id = k.ndr_id"
        " WHERE n.shipment_awb = ?",
        (awb,),
    ).fetchone()
    assert state == ("closed", "opt_out")
    assert e.app.state.conn.execute(
        "SELECT COUNT(*) FROM messages m JOIN cases k ON k.id = m.case_id"
        " JOIN ndr_events n ON n.ndr_id = k.ndr_id"
        " WHERE n.shipment_awb = ?",
        (awb,),
    ).fetchone() == (0,)  # ...and nobody was messaged


def test_a_tms_that_is_down_or_refuses_the_key_ends_the_run_without_crashing() -> None:
    e = Env(lang="en")
    open_ndrs(e, 2)
    e.fake.inject("ndr", *["500"] * 5)  # one run: five attempts
    r = poller(e).run_once()
    assert r.started == 0 and r.error == "TmsUnavailable" and cases(e) == 0
    bad = Poller(e.app.state.service, "wrong-key", max_per_run=5).run_once()
    assert bad.started == 0 and bad.error == "TmsAuthError"
    assert poller(e).run_once().started == 3  # next time it works


def test_the_key_and_customer_data_never_reach_a_log_or_the_database(
    caplog: pytest.LogCaptureFixture,
) -> None:
    e = Env(lang="en")
    open_ndrs(e, 2)
    with caplog.at_level(logging.DEBUG):
        poller(e).run_once()
    assert KEY not in caplog.text and "9000000000" not in caplog.text
    dump = repr(e.app.state.conn.execute("SELECT * FROM audit_events").fetchall())
    assert KEY not in dump


# ------------------------------------------------------------------ a polled case is a normal case


def test_a_polled_case_can_be_chatted_with_and_the_hooks_still_behave_as_before() -> None:
    e = Env(lang="en")
    poller(e).run_once()
    case_id = e.app.state.conn.execute("SELECT id FROM cases").fetchone()[0]
    svc = e.app.state.service
    assert "Shall I book" in svc.handle(case_id, "tomorrow evening")[0]
    start = e.start()  # the same AWB through the eval hook: a fresh conversation that opens, as always
    assert set(start) == {"conversation_id", "messages"} and start["messages"][0]["text"]
    assert "Shall I book" in e.say(start["conversation_id"], "tomorrow evening")[0]
    assert e.fake.applied(AWB) == 0  # still nothing booked until a yes


def test_polled_cases_get_reminders_but_hook_cases_never_do() -> None:
    e = Env(lang="en")
    poller(e).run_once()
    svc = e.app.state.service
    (case_id,) = (r[0] for r in e.app.state.conn.execute("SELECT id FROM cases"))
    assert svc._rt.conversations[case_id].reminders is True
    hooked = Env(lang="en")
    assert hooked.app.state.service._rt.conversations[hooked.start()["conversation_id"]].reminders is False
    e.start()  # a tester starting the same AWB through the hook takes the case back to "exactly as before"
    assert svc._rt.conversations[case_id].reminders is False
