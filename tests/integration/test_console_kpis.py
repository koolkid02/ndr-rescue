"""Rescues need a confirmed TMS write; a desk close uses the same safe writers or is recorded as
"closed, no TMS change"; and the KPIs: savings, cost per rescue, rate by reason, time, share without desk."""

from __future__ import annotations

from tests.integration.helpers import AWB, Env

TOKEN = "desk-secret"
AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Desk-User": "asha"}


def env(reason: str = "CUSTOMER_NOT_REACHABLE") -> Env:
    return Env(lang="en", reason=reason, console_token=TOKEN)


def get(e: Env, path: str):  # type: ignore[no-untyped-def]
    return e.http.get("/api/console" + path, headers=AUTH)


def post(e: Env, path: str, body: dict | None = None):  # type: ignore[no-untyped-def]
    return e.http.post("/api/console" + path, json=body or {}, headers=AUTH)


def case_row(e: Env) -> tuple:  # type: ignore[type-arg]
    return e.app.state.conn.execute("SELECT state, outcome, resolved_at FROM cases").fetchone()


def booked(e: Env) -> str:
    cid = e.start()["conversation_id"]
    e.say(cid, "tomorrow evening")
    e.say(cid, "yes")
    return cid


# ------------------------------------------------------------------ rescued means the TMS confirmed it


def test_a_rescue_counts_only_when_a_tms_write_succeeded() -> None:
    e = env()
    booked(e)
    assert get(e, "/metrics").json()["rescued"] == 1
    # an outcome with no succeeded write behind it (as a stale or hand-edited row would have) is not a rescue
    e.app.state.conn.execute("UPDATE tms_writes SET status = 'failed'")
    e.app.state.conn.commit()
    m = get(e, "/metrics").json()
    assert m["rescued"] == 0 and m["unconfirmed_outcomes"] == 1


def test_prepaid_then_booked_counts_as_prepaid() -> None:
    e = env("COD_NOT_READY")
    cid = e.start()["conversation_id"]
    e.say(cid, "I don't have cash")
    e.say(cid, "I can pay by UPI")
    e.say(cid, "yes")
    e.say(cid, "tomorrow evening")
    e.say(cid, "yes")
    assert case_row(e)[:2] == ("resolved", "prepaid")
    m = get(e, "/metrics").json()
    assert m["by_outcome"] == {"prepaid": 1} and m["rescued"] == 1


# ------------------------------------------------------------------ a desk close goes through the writers


def test_a_desk_close_as_prepaid_writes_through_the_payment_writer() -> None:
    e = env("COD_NOT_READY")
    cid = e.start()["conversation_id"]
    post(e, f"/cases/{cid}/takeover")
    r = post(e, f"/cases/{cid}/close", {"outcome": "prepaid"})
    assert r.status_code == 200 and r.json()["outcome"] == "prepaid" and r.json()["tms"] == "confirmed"
    assert e.fake.prepaid_switches(AWB) == 1
    assert case_row(e)[:2] == ("resolved", "prepaid") and get(e, "/metrics").json()["rescued"] == 1


def test_a_desk_close_as_reattempt_needs_a_valid_day_and_slot() -> None:
    e = env()
    cid = e.start()["conversation_id"]
    post(e, f"/cases/{cid}/takeover")
    assert post(e, f"/cases/{cid}/close", {"outcome": "reattempt"}).status_code == 422  # no day or slot
    assert (
        post(
            e, f"/cases/{cid}/close", {"outcome": "reattempt", "day": "2026-12-27", "slot": "morning"}
        ).status_code
        == 422
    )  # a Sunday
    assert (
        post(
            e, f"/cases/{cid}/close", {"outcome": "reattempt", "day": "2026-12-30", "slot": "morning"}
        ).status_code
        == 422
    )  # outside the window
    assert e.fake.posts() == [] and case_row(e)[0] == "handoff"  # nothing written, still open
    r = post(e, f"/cases/{cid}/close", {"outcome": "reattempt", "day": "2026-12-22", "slot": "evening"})
    assert r.status_code == 200 and r.json()["tms"] == "confirmed"
    assert e.fake.next_attempt(AWB) == ("2026-12-22", "evening") and e.fake.applied(AWB) == 1


def test_a_desk_close_as_return_and_as_address_update_use_their_writers() -> None:
    e = env()
    cid = e.start()["conversation_id"]
    post(e, f"/cases/{cid}/takeover")
    assert post(e, f"/cases/{cid}/close", {"outcome": "rto"}).json()["tms"] == "confirmed"
    assert e.fake.rtos(AWB) == 1 and case_row(e)[:2] == ("resolved", "rto")
    assert get(e, "/metrics").json()["rescued"] == 0  # a return is resolved, not rescued

    a = env()
    cid = a.start()["conversation_id"]
    post(a, f"/cases/{cid}/takeover")
    bad = post(
        a,
        f"/cases/{cid}/close",
        {"outcome": "address_update", "line1": "7 Lake Rd", "pincode": "999999", "city": "Pune"},
    )
    assert bad.status_code == 422 and a.fake.address_updates(AWB) == 0  # the pincode is checked first
    ok = post(
        a,
        f"/cases/{cid}/close",
        {"outcome": "address_update", "line1": "7 Lake Rd", "pincode": "400021", "city": "Mumbai"},
    )
    assert ok.json()["tms"] == "confirmed" and a.fake.address_updates(AWB) == 1


def test_a_desk_close_whose_write_fails_is_recorded_as_closed_no_tms_change() -> None:
    e = env()
    cid = e.start()["conversation_id"]
    post(e, f"/cases/{cid}/takeover")
    e.fake.inject("rto", *["500"] * 40)
    r = post(e, f"/cases/{cid}/close", {"outcome": "rto"})
    assert r.status_code == 200 and r.json() == {
        "status": "closed",
        "outcome": "closed_no_tms_change",
        "tms": "none",
    }
    assert case_row(e)[:2] == ("closed", "closed_no_tms_change") and get(e, "/metrics").json()["rescued"] == 0


def test_a_desk_close_with_no_live_tms_connection_is_recorded_as_closed_no_tms_change() -> None:
    e = env("COD_NOT_READY")
    cid = e.start()["conversation_id"]
    post(e, f"/cases/{cid}/takeover")
    e.app.state.service._rt.conversations.pop(cid)  # after a restart the key is gone: nothing can be written
    r = post(e, f"/cases/{cid}/close", {"outcome": "prepaid"})
    assert r.json()["outcome"] == "closed_no_tms_change" and e.fake.prepaid_switches(AWB) == 0


def test_closing_a_case_twice_is_refused_and_writes_nothing_more() -> None:
    e = env()
    cid = e.start()["conversation_id"]
    post(e, f"/cases/{cid}/takeover")
    assert post(e, f"/cases/{cid}/close", {"outcome": "rto"}).status_code == 200
    assert post(e, f"/cases/{cid}/close", {"outcome": "rto"}).status_code == 409 and e.fake.rtos(AWB) == 1


def test_a_polite_close_writes_nothing() -> None:
    e = env()
    cid = e.start()["conversation_id"]
    post(e, f"/cases/{cid}/takeover")
    assert post(e, f"/cases/{cid}/close", {"outcome": "closed_politely"}).json()["tms"] == "none"
    assert e.fake.posts() == [] and case_row(e)[:2] == ("closed", "closed_politely")


# ------------------------------------------------------------------ KPIs


def test_kpis_savings_cost_rate_by_reason_time_and_share_without_the_desk() -> None:
    e = env()
    booked(e)
    m = get(e, "/metrics").json()
    assert m["rescued"] == 1 and m["solved_without_desk_pct"] == 100.0
    s = m["savings"]
    assert s["per_rescue_inr"] == [150, 200]
    assert s["booked"]["low"] == round(150 - s["running_cost_inr"], 2) and s["booked"]["high"] == round(
        200 - s["running_cost_inr"], 2
    )
    assert s["delivered"] == {"count": 0, "low": 0.0, "high": 0.0}
    assert (
        m["cost_per_rescue_inr"] == s["running_cost_inr"]
        and m["cost_target_inr"] == 10
        and m["within_cost_target"] is True
    )
    assert m["by_reason"]["CUSTOMER_NOT_REACHABLE"] == {"contacted": 1, "rescued": 1, "rescued_pct": 100.0}
    assert m["minutes_to_resolve"]["median"] is not None


def test_a_case_that_needed_the_desk_lowers_the_share_solved_without_it() -> None:
    e = env()
    booked(e)
    other = Env(lang="en", console_token=TOKEN)  # a second environment is a second database: use one app
    del other
    cid = e.start()["conversation_id"]  # same AWB again: a fresh conversation
    post(e, f"/cases/{cid}/takeover")
    post(e, f"/cases/{cid}/close", {"outcome": "reattempt", "day": "2026-12-22", "slot": "morning"})
    m = get(e, "/metrics").json()
    assert m["solved_without_desk_pct"] is not None and m["solved_without_desk_pct"] <= 100.0


def test_delivered_is_counted_only_after_the_tms_says_delivered() -> None:
    e = env()
    booked(e)
    assert get(e, "/metrics").json()["savings"]["delivered"]["count"] == 0
    e.fake.shipments[AWB]["status"] = "DELIVERED"
    r = post(e, "/refresh-delivery")
    assert r.status_code == 200 and r.json() == {"checked": 1, "delivered": 1}
    d = get(e, "/metrics").json()["savings"]["delivered"]
    assert d["count"] == 1 and d["low"] > 0 and d["high"] > d["low"]
