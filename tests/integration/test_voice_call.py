# ruff: noqa: E501
"""The phone step: a call once per case before the desk, only to allowed numbers, never at night or after STOP.
Keys and speech go through the same turn function as chat; the phone says only the brand and "your delivery".
Twilio is faked: nothing here places a real call."""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
from datetime import timedelta
from typing import Any
from urllib.parse import urlparse

import pytest

from app.chat import voice_text as vt
from app.chat.voice import CallFailed, TwilioCaller, to_e164
from app.config import Settings
from app.db import calls as calls_db
from app.llm.gemini import _BUDGET
from app.poller import Poller
from tests.conftest import KEY, MON
from tests.integration.helpers import AWB, Env, ist
from tests.integration.test_whatsapp import EXTRA, FROM, PHONE, TOKEN, Outbox, sign

BASE = "https://ndr.example.test"
DESK = {"Authorization": "Bearer desk-secret", "X-Desk-User": "asha"}
CUSTOMER = "9000000000"  # the number on the fake TMS order


class Placer:
    """Stands in for Twilio's Calls API: records each call that would be placed."""

    def __init__(self, fail: bool = False) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail = fail

    def place(self, to: str, answer_url: str, status_url: str, machine_detection: bool) -> str:
        if self.fail:
            raise CallFailed("twilio answered 500")
        self.calls.append({"to": to, "answer": answer_url, "status": status_url, "amd": machine_detection})
        return f"CA{len(self.calls):04d}"


def world(
    lang: str = "en", allowed: str = CUSTOMER, placer: Placer | None = None, **extra: Any
) -> tuple[Env, Placer, Outbox]:
    placer = placer if placer is not None else Placer()
    out = Outbox()
    settings = {**EXTRA, "calls_enabled": True, "public_base_url": BASE, "twilio_voice_from": "+14155550100",
                "calls_allowed_numbers": allowed, **extra}  # fmt: skip
    e = Env(
        lang=lang,
        console_token="desk-secret",
        settings_extra=settings,
        whatsapp_sender=out,
        call_placer=placer,
    )
    return e, placer, out


def polled(e: Env, hour: int = 10, minute: int = 0) -> str:
    e.at = ist(MON, hour, minute)
    Poller(e.app.state.service, KEY, max_per_run=5).run_once()
    return str(e.app.state.conn.execute("SELECT id FROM cases").fetchone()[0])


def run(e: Env, hour: int, minute: int = 0, days: int = 0) -> dict[str, int]:
    e.at = ist(MON + timedelta(days=days), hour, minute)
    return e.app.state.service.run_reminders()  # type: ignore[no-any-return]


def rows(e: Env, sql: str) -> list[tuple[Any, ...]]:
    return [tuple(r) for r in e.app.state.conn.execute(sql).fetchall()]


def call_now(e: Env, cid: str) -> str:
    """The reminder at 10:31 and the desk step at 11:02: the call goes out."""
    run(e, 10, 31)
    run(e, 11, 2)
    return str(e.app.state.service.chat_token(cid))


def hook(
    e: Env, path: str, params: dict[str, str] | None = None, *, signed: bool = True, token: str = TOKEN
) -> Any:
    params = {"CallSid": "CA0001", **(params or {})}
    headers = {"X-Twilio-Signature": sign(params, token=token, url=BASE + path)} if signed else {}
    return e.http.post(path, data=params, headers=headers)


def say_text(xml: str) -> list[str]:
    return re.findall(r"<Say[^>]*>(.*?)</Say>", xml)


def answered(e: Env, cid: str) -> tuple[str, str]:
    """The customer picks up: returns (token, the answer's TwiML)."""
    token = e.app.state.service.chat_token(cid)
    r = hook(e, f"/api/voice/answer/{token}")
    assert r.status_code == 200 and "text/xml" in r.headers["content-type"], r.text
    return token, r.text


def gather(e: Env, token: str, n: int, **params: str) -> str:
    r = hook(e, f"/api/voice/gather/{token}/{n}", params)
    assert r.status_code == 200, r.text
    return r.text  # type: ignore[no-any-return]


# ------------------------------------------------------------------ off unless set up


def test_it_is_off_by_default_and_needs_every_setting() -> None:
    assert Settings().calls_enabled is False and Settings().voice_ready() is False
    e = Env(lang="en")
    assert e.http.post("/api/voice/answer/x").status_code == 404 and e.app.state.service.calls is None
    for missing in ("twilio_voice_from", "calls_allowed_numbers", "public_base_url"):
        s = {
            **EXTRA,
            "calls_enabled": True,
            "public_base_url": BASE,
            "twilio_voice_from": "+1",
            "calls_allowed_numbers": CUSTOMER,
        }
        s[missing] = ""
        assert Env(lang="en", settings_extra=s).http.post("/api/voice/answer/x").status_code == 404
    assert (
        Settings(
            calls_enabled=True,
            public_base_url="http://plain",
            twilio_account_sid="a",
            twilio_auth_token="t",
            twilio_voice_from="+1",
            calls_allowed_numbers=CUSTOMER,
        ).voice_ready()
        is False
    )  # https only


def test_the_settings_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for k, v in (("CALLS_ENABLED", "true"), ("CALLS_ALLOWED_NUMBERS", "+91 98765 43210, 9000000000"),
                 ("PUBLIC_BASE_URL", "https://x.example/"), ("CALLS_GEMINI_SECONDS", "2"), ("TWILIO_VOICE_FROM", "+1415")):  # fmt: skip
        monkeypatch.setenv(k, v)
    s = Settings.from_env()
    assert s.calls_enabled and s.public_base_url == "https://x.example" and s.calls_gemini_seconds == 2.0
    assert s.allowed_call_numbers() == frozenset({"9876543210", "9000000000"})
    assert "1415" not in repr(s) and "9000000000" not in repr(s)


# ------------------------------------------------------------------ when the call goes out


def test_one_call_before_the_desk_after_the_reminder_goes_unanswered() -> None:
    e, placer, _ = world()
    cid = polled(e)
    assert run(e, 10, 31) == {"reminded": 1, "to_desk": 0}  # the reminder first, as before
    assert placer.calls == []
    assert run(e, 11, 2) == {"reminded": 0, "to_desk": 0, "called": 1}  # then the call, not the desk
    assert len(placer.calls) == 1 and placer.calls[0]["to"] == "+91" + CUSTOMER
    assert placer.calls[0]["amd"] is True
    assert rows(e, "SELECT COUNT(*) FROM handoffs") == [(0,)] and rows(e, "SELECT state FROM cases") == [
        ("messaged",)
    ]
    assert rows(e, "SELECT status, via FROM calls") == [("queued", "reminder")]
    run(e, 11, 10)
    run(e, 11, 14)  # while it rings: no second call and no desk
    assert len(placer.calls) == 1 and rows(e, "SELECT COUNT(*) FROM handoffs") == [(0,)]
    token = e.app.state.service.chat_token(cid)
    assert (
        placer.calls[0]["answer"] == f"{BASE}/api/voice/answer/{token}"
        and placer.calls[0]["status"] == f"{BASE}/api/voice/status/{token}"
    )


def test_a_number_not_on_the_list_goes_to_the_desk_as_before() -> None:
    e, placer, _ = world(allowed="9111111111")
    polled(e)
    run(e, 10, 31)
    assert run(e, 11, 2) == {"reminded": 0, "to_desk": 1} and placer.calls == []
    assert rows(e, "SELECT reason FROM handoffs") == [("no_reply_after_reminder",)]


def test_an_eval_hook_conversation_is_never_called() -> None:
    e, placer, _ = world()
    e.at = ist(MON, 10, 0)
    e.start()
    for h, m in ((10, 31), (11, 5), (14, 0)):
        run(e, h, m)
    assert placer.calls == [] and rows(e, "SELECT COUNT(*) FROM calls") == [(0,)]


def test_never_between_9_pm_and_9_am_it_waits_for_the_morning() -> None:
    e, placer, _ = world(
        calls_quiet_start="10:15", calls_quiet_end="12:00"
    )  # a short "night" inside the test day
    polled(e)
    run(e, 10, 31)
    assert run(e, 11, 2) == {"reminded": 0, "to_desk": 0}  # inside the quiet window: wait, no desk, no call
    assert placer.calls == [] and rows(e, "SELECT COUNT(*) FROM handoffs") == [(0,)]
    assert run(e, 11, 59) == {"reminded": 0, "to_desk": 0} and placer.calls == []
    assert (
        run(e, 12, 0) == {"reminded": 0, "to_desk": 0, "called": 1} or len(placer.calls) == 1
    )  # the first pass after it


def test_the_default_night_is_21_to_09_ist() -> None:
    e, placer, _ = world()
    polled(e, 20, 0)
    s = e.app.state.service
    run(e, 20, 31)  # reminder
    placed = [
        s.calls.plan(s.conversation(r[0]), "reminder", ist(MON, h, m))
        for r in rows(e, "SELECT id FROM cases")
        for h, m in ((20, 59),)
    ]
    assert placed == ["placed"] and len(placer.calls) == 1  # 20:59 is still day
    e2, p2, _ = world()
    polled(e2, 20, 0)
    run(e2, 20, 31)
    s2 = e2.app.state.service
    for h, m in ((21, 0), (23, 30), (3, 0), (8, 59)):
        assert (
            s2.calls.plan(s2.conversation(rows(e2, "SELECT id FROM cases")[0][0]), "reminder", ist(MON, h, m))
            == "wait"
        )
    assert p2.calls == []
    assert (
        s2.calls.plan(
            s2.conversation(rows(e2, "SELECT id FROM cases")[0][0]),
            "reminder",
            ist(MON + timedelta(days=1), 9, 0),
        )
        == "placed"
    )


def test_never_after_stop_or_when_a_person_has_the_case() -> None:
    e, placer, _ = world()
    cid = polled(e)
    e.at = ist(MON, 10, 5)
    e.app.state.service.handle(cid, "STOP")
    run(e, 10, 31)
    run(e, 11, 5)
    assert placer.calls == []
    e2, p2, _ = world()
    cid2 = polled(e2)
    e2.http.post(f"/api/console/cases/{cid2}/takeover", headers=DESK)
    run(e2, 10, 31)
    run(e2, 11, 5)
    assert p2.calls == []


def test_one_call_per_case_even_if_a_delivery_failure_comes_after_the_call() -> None:
    e, placer, _ = world()
    cid = polled(e)
    call_now(e, cid)
    e.app.state.service.calls.on_delivery_failed(cid, e.app.state.service.now())
    e.app.state.service.calls.place_pending(e.app.state.service.now())
    assert len(placer.calls) == 1 and rows(e, "SELECT COUNT(*) FROM calls") == [(1,)]


def test_a_placing_error_is_never_retried_and_the_case_goes_to_the_desk() -> None:
    e, placer, _ = world(placer=Placer(fail=True))
    polled(e)
    run(e, 10, 31)
    run(e, 11, 2)
    assert rows(e, "SELECT status FROM calls") == [("failed",)] and rows(
        e, "SELECT reason FROM handoffs"
    ) == [("call_failed",)]
    run(e, 11, 30)
    run(e, 12, 30)
    assert rows(e, "SELECT COUNT(*) FROM calls") == [(1,)]  # no second try


# ------------------------------------------------------------------ a WhatsApp message that fails to deliver


def status_hook(e: Env, params: dict[str, str], *, signed: bool = True) -> Any:
    url = EXTRA["twilio_webhook_url"].removesuffix("/twilio") + "/status"
    headers = {"X-Twilio-Signature": sign(params, url=url)} if signed else {}
    return e.http.post("/api/whatsapp/status", data=params, headers=headers)


def test_a_failed_whatsapp_delivery_calls_without_waiting_for_the_reminder() -> None:
    e, placer, _ = world()
    cid = polled(e)
    e.app.state.service.calls  # noqa: B018
    from app.db import conversations as db

    db.link_channel(e.app.state.conn, PHONE, cid, e.app.state.service.now())
    e.at = ist(MON, 10, 3)  # three minutes in: no reminder yet
    assert status_hook(e, {"MessageSid": "SM9", "MessageStatus": "delivered", "To": PHONE}).status_code == 204
    assert placer.calls == []  # delivered (or read) is not an event for the phone
    assert status_hook(e, {"MessageSid": "SM9", "MessageStatus": "failed", "To": PHONE}).status_code == 204
    assert len(placer.calls) == 1 and rows(e, "SELECT via FROM calls") == [("delivery_failed",)]
    status_hook(e, {"MessageSid": "SM9", "MessageStatus": "failed", "To": PHONE})  # the same report again
    assert len(placer.calls) == 1
    assert ("message", "delivery_failed") in rows(e, "SELECT node, decision FROM audit_events")


def test_a_failed_delivery_at_night_waits_for_the_morning() -> None:
    e, placer, _ = world()
    cid = polled(e, 20, 0)
    from app.db import conversations as db

    db.link_channel(e.app.state.conn, PHONE, cid, e.app.state.service.now())
    e.at = ist(MON, 22, 0)
    status_hook(e, {"MessageSid": "SM1", "MessageStatus": "undelivered", "To": PHONE})
    assert placer.calls == [] and rows(e, "SELECT status FROM calls") == [("pending",)]
    assert run(e, 23, 0) == {"reminded": 0, "to_desk": 0} and placer.calls == []
    assert run(e, 9, 5, days=1).get("called") == 1 and len(placer.calls) == 1


def test_the_status_report_needs_a_valid_signature() -> None:
    e, placer, _ = world()
    cid = polled(e)
    from app.db import conversations as db

    db.link_channel(e.app.state.conn, PHONE, cid, e.app.state.service.now())
    assert (
        status_hook(e, {"MessageSid": "S", "MessageStatus": "failed", "To": PHONE}, signed=False).status_code
        == 403
    )
    assert placer.calls == []


# ------------------------------------------------------------------ Twilio's requests are checked


@pytest.mark.parametrize(
    "path", ["/api/voice/answer/{t}", "/api/voice/gather/{t}/1", "/api/voice/status/{t}"]
)
def test_an_unsigned_or_wrongly_signed_request_is_refused_and_does_nothing(path: str) -> None:
    e, placer, _ = world()
    cid = polled(e)
    call_now(e, cid)
    path = path.format(t=e.app.state.service.chat_token(cid))
    before = rows(e, "SELECT status, turns FROM calls")
    assert hook(e, path, {"Digits": "9", "CallStatus": "failed"}, signed=False).status_code == 403
    assert hook(e, path, {"Digits": "9", "CallStatus": "failed"}, token="not-the-token").status_code == 403
    assert hook(e, path.replace("/api/voice", "/api/voice/"), {"Digits": "9"}).status_code in (403, 404, 307)
    assert rows(e, "SELECT status, turns FROM calls") == before and rows(
        e, "SELECT COUNT(*) FROM opt_outs"
    ) == [(0,)]


def test_a_wrong_link_token_is_404_even_when_signed() -> None:
    e, _, _ = world()
    assert hook(e, "/api/voice/answer/not-a-case.abc").status_code == 404


# ------------------------------------------------------------------ what the phone says


def test_the_opening_names_only_the_brand_and_your_delivery_and_offers_the_keys() -> None:
    e, _, _ = world()
    cid = polled(e)
    call_now(e, cid)
    _, xml = answered(e, cid)
    lines = say_text(xml)
    assert (
        "automated assistant" in lines[0]
        and "Wakefit" in lines[0]
        and "your" in lines[0]
        and "delivery" in lines[0]
    )
    assert lines[1] == "You can just tell me when you would like it, or press a key."  # no menu read out
    assert "Press 1" not in " ".join(lines)
    assert '<Gather input="speech dtmf"' in xml and 'numDigits="1"' in xml and 'language="en-IN"' in xml
    for forbidden in ("Test Person", "Kurta", "₹", "Rs", "rupee", "Bengaluru", "560", "MG Road", CUSTOMER):
        assert forbidden not in xml
    for banned in ("<Record", "recordingStatus", "Recording", "<Dial", "<Sms"):
        assert banned not in xml  # nothing is recorded, nothing is forwarded


def test_every_sentence_is_under_20_words_in_every_language() -> None:
    for lang, table in vt.TEXT.items():
        for key, text in table.items():
            words = len(re.sub(r"\{[a-z]+\}", "word", text).split())
            assert words < 20, (lang, key, words)
    assert (
        set(vt.TEXT) == {"en", "hinglish", "hi", "ta"}
        and vt.phone_lang(None) == "en"
        and vt.phone_lang("te") == "en"
    )  # type: ignore[arg-type]


@pytest.mark.parametrize("lang", ["en", "hinglish", "hi", "ta"])
def test_the_opening_is_in_the_customers_language(lang: str) -> None:
    e, _, _ = world(lang=lang)
    cid = polled(e)
    call_now(e, cid)
    _, xml = answered(e, cid)
    assert vt.line(lang, "hello", brand="Wakefit") in say_text(xml)[0].replace("&amp;", "&")
    assert f'language="{vt.VOICE[lang][1]}"' in xml


# ------------------------------------------------------------------ the keys


def booked_for(e: Env) -> int:
    return e.fake.applied(AWB)


def test_a_slot_key_is_read_back_and_one_confirms_the_booking() -> None:
    e, _, _ = world()
    cid = polled(e)
    call_now(e, cid)
    token, _ = answered(e, cid)
    xml = gather(e, token, 1, Digits="2")
    assert "afternoon" in " ".join(say_text(xml)) and "press 1 to confirm" in " ".join(say_text(xml))
    assert booked_for(e) == 0  # nothing is written until the customer confirms
    done = gather(e, token, 2, Digits="1")
    assert (
        "booked" in " ".join(say_text(done))
        and "<Hangup/>" in done
        and "afternoon" in " ".join(say_text(done))
    )
    assert booked_for(e) == 1 and e.fake.next_attempt(AWB) == ("2026-12-22", "afternoon")
    assert rows(e, "SELECT state, outcome FROM cases") == [("resolved", "reattempt")]
    assert rows(e, "SELECT outcome FROM calls") == [("booked",)]


def test_the_day_is_the_next_one_that_has_the_slot() -> None:
    e, _, _ = world()
    cid = polled(e, 16, 0)  # Monday 16:00 IST: today's slots have all passed their cutoffs
    run(e, 16, 31)
    run(e, 17, 2)
    token, _ = answered(e, cid)
    xml = " ".join(say_text(gather(e, token, 1, Digits="3")))
    assert "tomorrow" in xml and "evening" in xml
    s = e.app.state.service
    assert (
        s.calls._next_day("evening", ist(MON + timedelta(days=5), 16, 0)).weekday() == 0
    )  # Saturday asks, Sunday skipped: Monday


def test_key_2_changes_the_choice_and_other_keys_repeat_the_menu() -> None:
    e, _, _ = world()
    cid = polled(e)
    call_now(e, cid)
    token, _ = answered(e, cid)
    gather(e, token, 1, Digits="1")
    xml = gather(e, token, 2, Digits="2")  # "no": choose again
    assert "Press 1 for morning" in " ".join(say_text(xml)) or "Press 1" in " ".join(say_text(xml))
    odd = gather(e, token, 3, Digits="7")
    assert "did not catch" in " ".join(say_text(odd)) and "Press 1 for morning" in " ".join(say_text(odd))
    assert booked_for(e) == 0


def test_key_9_is_a_real_stop() -> None:
    e, _, _ = world()
    cid = polled(e)
    call_now(e, cid)
    token, _ = answered(e, cid)
    xml = gather(e, token, 1, Digits="9")
    assert "will not contact you again" in " ".join(say_text(xml)) and "<Hangup/>" in xml
    assert (
        rows(e, "SELECT COUNT(*) FROM opt_outs") == [(1,)] and e.fake.opt_outs(AWB) == 1
    )  # the TMS opt-out was written
    assert rows(e, "SELECT outcome FROM calls") == [("stopped",)]
    assert db_opted(e, cid) and run(e, 14, 0) == {"reminded": 0, "to_desk": 0}


def db_opted(e: Env, cid: str) -> bool:
    from app.db import conversations as db

    return db.case_opted_out(e.app.state.conn, cid)


def test_key_0_hands_to_a_person_without_a_write() -> None:
    e, _, _ = world()
    cid = polled(e)
    call_now(e, cid)
    token, _ = answered(e, cid)
    xml = gather(e, token, 1, Digits="0")
    assert "person from the delivery desk" in " ".join(say_text(xml)) and "<Hangup/>" in xml
    assert rows(e, "SELECT reason FROM handoffs") == [("customer_asked_for_person",)] and e.fake.posts() == []


# ------------------------------------------------------------------ speech goes through the same turn


def test_speech_is_the_same_turn_as_a_typed_message() -> None:
    e, _, _ = world()
    cid = polled(e)
    call_now(e, cid)
    token, _ = answered(e, cid)
    xml = gather(e, token, 1, SpeechResult="tomorrow evening please", Confidence="0.9")
    said = " ".join(say_text(xml))
    assert "evening" in said and "press 1 to confirm" in said and booked_for(e) == 0
    yes = gather(e, token, 2, SpeechResult="yes")
    assert "booked" in " ".join(say_text(yes)) and booked_for(e) == 1
    texts = [r[0] for r in rows(e, "SELECT masked_text FROM messages WHERE sender = 'customer'")]
    assert "tomorrow evening please" in texts and "yes" in texts  # in the thread, masked like any message


def test_unclear_speech_offers_the_keys_and_silence_twice_goes_to_the_desk() -> None:
    e, _, _ = world()
    cid = polled(e)
    call_now(e, cid)
    token, _ = answered(e, cid)
    unclear = " ".join(say_text(gather(e, token, 1, SpeechResult="hmm blah")))
    assert "Press 1 for morning" in unclear
    first = " ".join(say_text(gather(e, token, 2)))  # nothing heard
    assert "did not catch" in first
    last = gather(e, token, 3)  # nothing heard again
    assert "<Hangup/>" in last and "could not hear you" in " ".join(say_text(last))
    assert rows(e, "SELECT reason FROM handoffs") == [("call_no_input",)] and rows(
        e, "SELECT outcome FROM calls"
    ) == [("no_input",)]


def test_the_model_gets_3_seconds_on_a_call_and_its_normal_time_in_chat() -> None:
    seen: list[float | None] = []

    class Spy:
        def classify(self, req: Any) -> Any:
            seen.append(_BUDGET.get())
            from app.llm.intent import IntentResult

            return IntentResult(intent="other", confidence=0.0, status="timeout")  # type: ignore[call-arg]

    def make() -> tuple[Env, str]:
        e = Env(
            lang="en",
            console_token="desk-secret",
            classifier=Spy(),
            settings_extra={
                **EXTRA,
                "calls_enabled": True,
                "public_base_url": BASE,
                "twilio_voice_from": "+1415",
                "calls_allowed_numbers": CUSTOMER,
            },
            whatsapp_sender=Outbox(),
            call_placer=Placer(),
        )
        return e, polled(e)

    e, cid = make()
    e.app.state.service.handle(cid, "tell me a joke")
    assert seen == [None]  # in chat the model keeps its normal time
    seen.clear()
    e2, cid2 = make()
    call_now(e2, cid2)
    token, _ = answered(e2, cid2)
    gather(e2, token, 1, SpeechResult="tell me a joke")
    assert seen == [3.0] and _BUDGET.get() is None  # on the call: 3 seconds, and the limit does not leak


def test_the_gemini_time_budget_shortens_the_post_timeout() -> None:
    from app.llm.gemini import GeminiClassifier, time_budget
    from app.llm.intent import IntentRequest

    timeouts: list[float] = []

    def post(url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
        timeouts.append(timeout)
        return 200, b'{"candidates":[{"content":{"parts":[{"text":"{}"}]}}]}'

    g = GeminiClassifier("k", "m", post=post, timeout=8.0)
    from app.privacy.masker import mask

    req = IntentRequest(mask("I will pay online", None), "en", "asking", "CUSTOMER_NOT_REACHABLE")
    try:
        g.classify(req)
    except Exception:  # noqa: BLE001,S110
        pass
    with time_budget(3.0):
        try:
            g.classify(req)
        except Exception:  # noqa: BLE001,S110
            pass
    assert timeouts and timeouts[-1] == 3.0 and (len(timeouts) == 1 or timeouts[0] == 8.0)


# ------------------------------------------------------------------ an address is not for the phone


def test_an_address_change_sends_the_chat_link_when_there_is_a_chat() -> None:
    e, _, out = world()
    cid = polled(e)
    from app.db import conversations as db

    db.link_channel(e.app.state.conn, PHONE, cid, e.app.state.service.now())
    call_now(e, cid)
    out.sent.clear()
    token, _ = answered(e, cid)
    xml = gather(e, token, 1, SpeechResult="I want to change my address")
    assert "sent a link to your chat" in " ".join(say_text(xml)) and "<Hangup/>" in xml
    assert len(out.sent) == 1 and out.sent[0][0] == PHONE and f"{BASE}/c/{token}" in out.sent[0][1]
    assert rows(e, "SELECT outcome FROM calls") == [("link_sent",)] and e.fake.posts() == []


def test_an_address_change_without_a_chat_goes_to_the_desk() -> None:
    e, _, _ = world()
    cid = polled(e)
    call_now(e, cid)
    token, _ = answered(e, cid)
    xml = gather(e, token, 1, SpeechResult="I want to change my address")
    assert "delivery desk will help" in " ".join(say_text(xml)) and rows(
        e, "SELECT reason FROM handoffs"
    ) == [("address_on_call",)]


# ------------------------------------------------------------------ repeats and endings


def test_a_repeated_delivery_of_the_same_turn_gets_the_same_answer_and_books_once() -> None:
    e, _, _ = world()
    cid = polled(e)
    call_now(e, cid)
    token, _ = answered(e, cid)
    gather(e, token, 1, Digits="2")
    first = gather(e, token, 2, Digits="1")
    again = gather(e, token, 2, Digits="1")  # Twilio sends the same request again
    assert again == first and booked_for(e) == 1 and len(e.fake.posts()) == 1
    assert len(rows(e, "SELECT id FROM messages WHERE sender = 'customer'")) == 2  # not three
    assert "<Hangup/>" in gather(e, token, 9, Digits="1")  # a turn that is not current: hang up, do nothing


def test_voicemail_busy_no_answer_and_failed_go_straight_to_the_desk() -> None:
    for status in ("busy", "no-answer", "failed", "canceled"):
        e, _, _ = world()
        cid = polled(e)
        token = call_now(e, cid)
        r = hook(e, f"/api/voice/status/{token}", {"CallStatus": status})
        assert r.status_code == 204
        assert rows(e, "SELECT reason FROM handoffs") == [("call_unanswered",)], status
        assert hook(e, f"/api/voice/status/{token}", {"CallStatus": status}).status_code == 204  # a repeat
        assert rows(e, "SELECT COUNT(*) FROM handoffs") == [(1,)]
    e, _, _ = world()
    cid = polled(e)
    call_now(e, cid)
    xml = hook(
        e, f"/api/voice/answer/{e.app.state.service.chat_token(cid)}", {"AnsweredBy": "machine_start"}
    ).text
    assert "<Hangup/>" in xml and "<Say" not in xml  # nothing is left on a voicemail
    assert rows(e, "SELECT reason FROM handoffs") == [("call_voicemail",)] and rows(
        e, "SELECT status FROM calls"
    ) == [("voicemail",)]


def test_a_finished_booking_call_does_not_send_the_case_to_the_desk() -> None:
    e, _, _ = world()
    cid = polled(e)
    token = call_now(e, cid)
    answered(e, cid)
    gather(e, token, 1, Digits="2")
    gather(e, token, 2, Digits="1")
    hook(e, f"/api/voice/status/{token}", {"CallStatus": "completed"})
    assert rows(e, "SELECT COUNT(*) FROM handoffs") == [(0,)] and rows(e, "SELECT state FROM cases") == [
        ("resolved",)
    ]


def test_a_customer_who_hangs_up_without_choosing_goes_to_the_desk() -> None:
    e, _, _ = world()
    cid = polled(e)
    token = call_now(e, cid)
    answered(e, cid)
    hook(e, f"/api/voice/status/{token}", {"CallStatus": "completed"})
    assert rows(e, "SELECT reason FROM handoffs") == [("call_ended_without_result",)]


def test_a_call_with_no_result_for_15_minutes_goes_to_the_desk() -> None:
    e, placer, _ = world()
    polled(e)
    run(e, 10, 31)
    run(e, 11, 2)
    assert run(e, 11, 10) == {"reminded": 0, "to_desk": 0}
    run(e, 11, 30)  # more than 15 minutes since the call went out, and Twilio never reported back
    assert rows(e, "SELECT reason FROM handoffs") == [("no_reply_after_reminder",)] and len(placer.calls) == 1


# ------------------------------------------------------------------ the timeline and the console


def test_the_call_is_in_the_timeline_and_the_console() -> None:
    e, _, _ = world()
    cid = polled(e)
    token = call_now(e, cid)
    answered(e, cid)
    gather(e, token, 1, Digits="2")
    gather(e, token, 2, Digits="1")
    d = e.http.get(f"/api/console/cases/{cid}", headers=DESK).json()
    steps = [(t["kind"], t["what"]) for t in d["timeline"] if t["kind"] == "call"]
    assert steps[:2] == [("call", "placed"), ("call", "answered")] and ("call", "ended") in steps
    assert d["case"]["call_status"] == "in_progress" and d["case"]["call_outcome"] == "booked"
    listed = e.http.get("/api/console/cases", headers=DESK).json()
    assert listed[0]["call_status"] == "in_progress"
    page = e.http.get("/console").text
    assert "Phone call:" in page and "call_status" in page


# ------------------------------------------------------------------ nothing private leaves, nothing is kept


def test_no_phone_number_or_speech_text_in_the_logs(caplog: pytest.LogCaptureFixture) -> None:
    secret_speech = "please deliver tomorrow evening zebra"
    with caplog.at_level(logging.DEBUG):
        e, _, _ = world()
        cid = polled(e)
        token = call_now(e, cid)
        answered(e, cid)
        gather(e, token, 1, SpeechResult=secret_speech)
        e2, _, _ = world(placer=Placer(fail=True))
        polled(e2)
        run(e2, 10, 31)
        run(e2, 11, 2)
    assert CUSTOMER not in caplog.text and "zebra" not in caplog.text and TOKEN not in caplog.text
    dump = repr(rows(e, "SELECT * FROM audit_events")) + repr(rows(e, "SELECT * FROM calls"))
    assert CUSTOMER not in dump and "zebra" not in dump  # the timeline holds kinds and counts, not words
    assert rows(
        e, "SELECT COUNT(*) FROM pragma_table_info('calls') WHERE name LIKE '%phone%' OR name LIKE '%record%'"
    ) == [(0,)]


# ------------------------------------------------------------------ the Twilio client


def test_the_caller_posts_to_the_calls_api_and_asks_for_no_recording() -> None:
    sent: list[tuple[str, dict[str, str], bytes]] = []

    def post(url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
        sent.append((url, headers, body))
        return 201, b'{"sid": "CA123"}'

    c = TwilioCaller("ACsid", "secret-token", "+14155550100", post=post)
    assert c.place("+919000000000", f"{BASE}/a", f"{BASE}/s", True) == "CA123"
    url, headers, body = sent[0]
    assert url == "https://api.twilio.com/2010-04-01/Accounts/ACsid/Calls.json"
    assert headers["Authorization"] == "Basic " + base64.b64encode(b"ACsid:secret-token").decode()
    text = body.decode()
    assert (
        "To=%2B919000000000" in text and "From=%2B14155550100" in text and "MachineDetection=Enable" in text
    )
    assert "Record" not in text and "Recording" not in text and "secret-token" not in repr(c)
    assert "MachineDetection" not in sent_body(post_one(False))


def post_one(amd: bool) -> bytes:
    got: list[bytes] = []

    def post(url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
        got.append(body)
        return 201, b'{"sid": "CA1"}'

    TwilioCaller("a", "t", "+1", post=post).place("+91", "u", "s", amd)
    return got[0]


def sent_body(b: bytes) -> str:
    return b.decode()


@pytest.mark.parametrize("answer", [(500, b"{}"), (429, b"{}"), (400, b"{}"), (201, b"not json")])
def test_the_caller_never_retries(answer: tuple[int, bytes]) -> None:
    n = [0]

    def post(url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
        n[0] += 1
        return answer

    with pytest.raises(CallFailed):
        TwilioCaller("a", "t", "+1", post=post).place("+91", "u", "s", True)
    assert n[0] == 1  # a second attempt could ring the customer twice


def test_a_timeout_is_not_retried_either() -> None:
    n = [0]

    def post(url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
        n[0] += 1
        raise TimeoutError

    with pytest.raises(CallFailed):
        TwilioCaller("a", "t", "+1", post=post).place("+91", "u", "s", True)
    assert n[0] == 1


def test_numbers_become_e164_with_91_for_ten_digits() -> None:
    assert to_e164("9000000000") == "+919000000000" and to_e164("+91 90000 00000") == "+919000000000"
    assert to_e164("919000000000") == "+919000000000" and to_e164("+14155550100") == "+14155550100"


def test_the_rows_have_one_call_per_case_and_no_number() -> None:
    e, _, _ = world()
    cid = polled(e)
    from datetime import UTC, datetime

    now = datetime.now(UTC)
    assert calls_db.create_pending(e.app.state.conn, cid, "reminder", now) is True
    assert calls_db.create_pending(e.app.state.conn, cid, "delivery_failed", now) is False
    assert urlparse(BASE).scheme == "https" and hmac and hashlib and FROM  # (imports used)
