"""One reminder after 30 minutes without a reply, then the desk after 30 more. Never after STOP or a
handoff, never at night (21:00-09:00 IST, configurable), never for an eval-hook conversation. Fake clock."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from app.poller import Poller
from tests.conftest import KEY, MON
from tests.integration.helpers import Env, ist
from tests.integration.test_whatsapp import PHONE, inbound, world

TOKEN = "desk-secret"
AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Desk-User": "asha"}


def polled(hour: int = 10, minute: int = 0, **extra: Any) -> tuple[Env, str]:
    """An env whose one open NDR was started by the poller at hour:minute IST on Monday 21 Dec."""
    e = Env(lang="en", console_token=TOKEN, **extra)
    e.at = ist(MON, hour, minute)
    Poller(e.app.state.service, KEY, max_per_run=5).run_once()
    case_id = e.app.state.conn.execute("SELECT id FROM cases").fetchone()[0]
    return e, case_id


def at(e: Env, hour: int, minute: int = 0, days: int = 0) -> dict[str, int]:
    e.at = ist(MON + timedelta(days=days), hour, minute)
    return e.app.state.service.run_reminders()  # type: ignore[no-any-return]


def agent_texts(e: Env) -> list[str]:
    rows = e.app.state.conn.execute(
        "SELECT masked_text FROM messages WHERE sender = 'agent' ORDER BY created_at, rowid"
    )
    return [r[0] for r in rows]


def count(e: Env, sql: str) -> int:
    return int(e.app.state.conn.execute(sql).fetchone()[0])


def reminders_sent(e: Env) -> int:
    return sum(1 for t in agent_texts(e) if "gentle reminder" in t.lower())


# ------------------------------------------------------------------ the two steps


def test_a_reminder_after_30_minutes_of_silence_and_the_desk_after_30_more() -> None:
    e, cid = polled(10, 0)
    assert at(e, 10, 29) == {"reminded": 0, "to_desk": 0} and reminders_sent(e) == 0  # not yet
    assert at(e, 10, 31) == {"reminded": 1, "to_desk": 0} and reminders_sent(e) == 1
    assert count(e, "SELECT reminder_count FROM cases") == 1
    assert at(e, 10, 32) == {"reminded": 0, "to_desk": 0}  # never a second reminder
    assert at(e, 11, 0) == {"reminded": 0, "to_desk": 0}  # the reminder went at 10:31: the desk is due 11:01
    assert count(e, "SELECT COUNT(*) FROM handoffs") == 0
    assert at(e, 11, 2) == {"reminded": 0, "to_desk": 1}
    assert e.app.state.conn.execute("SELECT reason FROM handoffs").fetchone() == ("no_reply_after_reminder",)
    assert e.app.state.conn.execute("SELECT state FROM cases").fetchone() == ("handoff",)
    assert (
        at(e, 14, 0) == {"reminded": 0, "to_desk": 0} and reminders_sent(e) == 1
    )  # and nothing more after that


def test_the_reminder_is_in_the_customers_thread_and_in_their_language() -> None:
    e, cid = polled(10, 0)
    at(e, 10, 31)
    token = e.app.state.service.chat_token(cid)
    thread = [m["text"] for m in e.http.get(f"/api/chat/{token}/messages").json()["messages"]]
    assert "gentle reminder" in thread[-1].lower() and "Reply STOP" in thread[-1] and "Kurta" in thread[-1]
    h = Env(lang="hinglish")
    h.at = ist(MON, 10, 0)
    Poller(h.app.state.service, KEY).run_once()
    at(h, 10, 31)
    assert "reminder" in agent_texts(h)[-1].lower() and "kripya" in agent_texts(h)[-1]


def test_a_reply_before_30_minutes_means_no_reminder() -> None:
    e, cid = polled(10, 0)
    e.at = ist(MON, 10, 20)
    e.app.state.service.handle(cid, "kal shaam")
    at(e, 10, 55)  # 35 minutes after the opening, but the customer wrote at 10:20 and we answered
    assert reminders_sent(e) == 0


def test_a_reply_after_the_reminder_means_no_desk_handoff() -> None:
    e, cid = polled(10, 0)
    at(e, 10, 31)
    e.at = ist(MON, 10, 40)
    e.app.state.service.handle(cid, "tomorrow evening")  # they answered; we asked to confirm
    assert at(e, 11, 5) == {"reminded": 0, "to_desk": 0}  # 25 min after our question: not yet
    assert count(e, "SELECT COUNT(*) FROM handoffs") == 0


# ------------------------------------------------------------------ never after STOP or a handoff


def test_never_after_stop() -> None:
    e, cid = polled(10, 0)
    e.at = ist(MON, 10, 5)
    e.app.state.service.handle(cid, "STOP")
    assert at(e, 12, 0) == {"reminded": 0, "to_desk": 0} and reminders_sent(e) == 0


def test_never_after_a_handoff_or_a_desk_takeover() -> None:
    e, cid = polled(10, 0)
    e.http.post(f"/api/console/cases/{cid}/takeover", headers=AUTH)
    assert at(e, 12, 0) == {"reminded": 0, "to_desk": 0} and reminders_sent(e) == 0
    e2, cid2 = polled(10, 0)
    e2.at = ist(MON, 10, 5)
    e2.app.state.service.handle(cid2, "hmm")
    e2.app.state.service.handle(cid2, "what")
    e2.app.state.service.handle(cid2, "huh")  # three unclear messages: the agent hands over
    assert count(e2, "SELECT COUNT(*) FROM handoffs") == 1
    assert at(e2, 14, 0) == {"reminded": 0, "to_desk": 0}


def test_a_stop_between_the_reminder_and_the_desk_step_cancels_the_desk_step() -> None:
    e, cid = polled(10, 0)
    at(e, 10, 31)
    e.at = ist(MON, 10, 45)
    e.app.state.service.handle(cid, "STOP")
    assert at(e, 11, 30) == {"reminded": 0, "to_desk": 0} and count(e, "SELECT COUNT(*) FROM handoffs") == 0


# ------------------------------------------------------------------ never at night


def test_no_reminder_at_night_it_waits_for_the_morning() -> None:
    e, cid = polled(20, 40)  # opened at 20:40; the reminder is due 21:10, which is night
    assert at(e, 21, 10) == {"reminded": 0, "to_desk": 0}
    assert at(e, 23, 59) == {"reminded": 0, "to_desk": 0}
    assert at(e, 3, 0, days=1) == {"reminded": 0, "to_desk": 0}
    assert at(e, 8, 59, days=1) == {"reminded": 0, "to_desk": 0} and reminders_sent(e) == 0
    assert at(e, 9, 0, days=1) == {"reminded": 1, "to_desk": 0}  # first run after 09:00
    assert at(e, 9, 20, days=1) == {"reminded": 0, "to_desk": 0}
    assert at(e, 9, 31, days=1) == {"reminded": 0, "to_desk": 1}  # the 30 minutes run from the reminder


def test_the_quiet_hours_are_configurable() -> None:
    e, cid = polled(20, 40, settings_extra={"reminder_quiet_start": "22:00", "reminder_quiet_end": "07:00"})
    assert at(e, 21, 10) == {"reminded": 1, "to_desk": 0}  # 21:10 is not night with these hours
    f, _ = polled(6, 0, settings_extra={"reminder_quiet_start": "22:00", "reminder_quiet_end": "07:00"})
    assert at(f, 6, 40) == {"reminded": 0, "to_desk": 0} and at(f, 7, 0) == {"reminded": 1, "to_desk": 0}


def test_a_bad_quiet_hours_setting_stops_the_start_up() -> None:
    import pytest

    with pytest.raises(ValueError, match="HH:MM"):
        Env(lang="en", settings_extra={"reminder_quiet_start": "9pm"})


# ------------------------------------------------------------------ who gets reminders


def test_an_eval_hook_conversation_never_gets_a_reminder_or_a_handoff() -> None:
    e = Env(lang="en")
    e.at = ist(MON, 10, 0)
    cid = e.start()["conversation_id"]
    for h, m in ((10, 45), (12, 0), (15, 0)):
        assert at(e, h, m) == {"reminded": 0, "to_desk": 0}
    assert reminders_sent(e) == 0 and count(e, "SELECT COUNT(*) FROM handoffs") == 0
    assert "Shall I book" in e.say(cid, "tomorrow evening")[0]  # and it still answers as before


def test_a_whatsapp_case_gets_the_reminder_on_the_linked_number_once() -> None:
    e, out = world()
    e.at = ist(MON, 10, 0)
    inbound(e, "hi", sid="SM1")
    assert len(out.sent) == 1
    at(e, 10, 31)
    assert len(out.sent) == 2 and out.sent[1][0] == PHONE and "reminder" in out.sent[1][1].lower()
    at(e, 10, 40)
    assert len(out.sent) == 2


def test_a_reminder_to_an_opted_out_number_is_not_sent_even_if_the_stop_arrives_at_the_same_moment() -> None:
    e, out = world()
    e.at = ist(MON, 10, 0)
    inbound(e, "hi", sid="SM1")
    cid = e.app.state.conn.execute("SELECT id FROM cases").fetchone()[0]
    e.app.state.conn.execute(  # the opt-out is recorded just before the pass looks at the case
        "INSERT OR IGNORE INTO opt_outs VALUES ((SELECT phone_hash FROM pii_customers LIMIT 1), ?, 't')",
        (cid,),
    )
    e.app.state.conn.commit()
    at(e, 10, 31)
    assert len(out.sent) == 1


def test_the_reminder_settings_are_read_from_the_environment(monkeypatch: Any) -> None:
    from app.config import Settings

    for k, v in (("REMINDER_AFTER_MINUTES", "10"), ("REMINDER_DESK_AFTER_MINUTES", "20"),
                 ("REMINDER_QUIET_START", "22:30"), ("REMINDER_QUIET_END", "08:15"),
                 ("REMINDER_INTERVAL_SECONDS", "0")):  # fmt: skip
        monkeypatch.setenv(k, v)
    s = Settings.from_env()
    assert (s.reminder_after_minutes, s.reminder_desk_after_minutes, s.reminder_interval_seconds) == (
        10,
        20,
        0,
    )
    assert (s.reminder_quiet_start, s.reminder_quiet_end) == ("22:30", "08:15")
