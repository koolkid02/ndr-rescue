# ruff: noqa: E501
"""The phone as an assistant: it answers questions, opens without a menu, rings the demo number on request,
and (trial mode only) believes an unsigned request that carries the call's own secret."""

from __future__ import annotations

import logging
import re
from datetime import timedelta
from typing import Any

import pytest

from app.agent.service import TurnInfo
from app.chat import voice_text as vt
from app.chat.voice import CallFailed, TwilioCaller
from app.config import Settings
from app.poller import Poller
from tests.conftest import KEY, MON
from tests.integration.helpers import AWB, Env, ist
from tests.integration.test_voice_call import (
    BASE,
    CUSTOMER,
    DESK,
    answered,
    call_now,
    gather,
    hook,
    polled,
    rows,
    run,
    say_text,
    world,
)
from tests.integration.test_whatsapp import EXTRA, SID, Outbox, inbound

DEMO = "9876543210"
LANGS = ["en", "hinglish", "hi", "ta"]

QUESTIONS = {
    "who": {"en": "who is this", "hinglish": "aap kaun ho", "hi": "आप कौन हैं", "ta": "நீங்கள் யார்"},
    "scam": {"en": "is this a scam", "hinglish": "kya yeh scam hai", "hi": "क्या यह धोखाधड़ी है", "ta": "இது மோசடியா"},
    "discount": {"en": "can I get a discount", "hinglish": "discount milega kya", "hi": "छूट मिलेगी क्या", "ta": "தள்ளுபடி கிடைக்குமா"},
    "why": {"en": "why did the delivery fail", "hinglish": "delivery kyun fail hui", "hi": "डिलीवरी क्यों नहीं हुई", "ta": "டெலிவரி ஏன் ஆகவில்லை"},
    "paid": {"en": "I already paid", "hinglish": "maine pehle hi pay kar diya", "hi": "मैंने पहले ही पैसे दे दिए", "ta": "நான் ஏற்கனவே பணம் செலுத்திவிட்டேன்"},
}  # fmt: skip
ANSWER = {
    "who": "st_who",
    "scam": "st_scam",
    "discount": "no_concession",
    "paid": "paid",
    "why": "why_nr",
}  # reason: not reachable


# ------------------------------------------------------------------ an assistant, not a menu


@pytest.mark.parametrize("lang", LANGS)
def test_the_opening_asks_for_a_time_and_does_not_read_the_keys(lang: str) -> None:
    e, _, _ = world(lang=lang)
    cid = polled(e)
    call_now(e, cid)
    _, xml = answered(e, cid)
    lines = [x.replace("&amp;", "&") for x in say_text(xml)]
    assert lines[1] == vt.line(lang, "ask") and vt.line(lang, "menu") not in lines
    assert "0 " not in lines[1] and "9" not in lines[1]  # no key list: just the invitation


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("question", list(QUESTIONS))
def test_each_question_gets_a_short_real_answer_then_asks_for_a_day_and_time(
    question: str, lang: str
) -> None:
    e, _, _ = world(lang=lang)
    cid = polled(e)
    call_now(e, cid)
    token, _ = answered(e, cid)
    xml = gather(e, token, 1, SpeechResult=QUESTIONS[question][lang])
    lines = [x.replace("&amp;", "&") for x in say_text(xml)]
    assert lines[0] == vt.line(lang, ANSWER[question], brand="Wakefit"), (question, lang, lines)
    assert lines[-1] == vt.line(lang, "when")  # and then the one question
    assert vt.line(lang, "menu") not in lines  # nothing was misunderstood: no key list
    assert all(len(re.sub(r"\{[a-z]+\}", "x", ln).split()) < 20 for ln in lines)
    spoken = " ".join(lines)
    for private in ("Test Person", "Kurta", "₹", "499", "Bengaluru", "MG Road", CUSTOMER):
        assert private not in spoken  # no item, name, address or amount, whatever was asked
    assert (
        "<Hangup/>" not in xml and e.fake.posts() == [] and rows(e, "SELECT COUNT(*) FROM handoffs") == [(0,)]
    )


def test_a_discount_is_declined_without_a_promise_and_never_offers_a_return_or_payment() -> None:
    e, _, _ = world()
    cid = polled(e)
    call_now(e, cid)
    token, _ = answered(e, cid)
    said = " ".join(say_text(gather(e, token, 1, SpeechResult="give me a discount")))
    assert "cannot arrange that" in said and "refund" not in said.lower() and "free" not in said.lower()
    assert "return" not in said.lower() and "online" not in said.lower() and "prepaid" not in said.lower()


def test_the_answer_depends_on_why_the_delivery_failed() -> None:
    for reason, key in (
        ("ADDRESS_ISSUE", "why_addr"),
        ("COD_NOT_READY", "why_cod"),
        ("CUSTOMER_REFUSED", "why_ref"),
    ):
        e, _, _ = world()
        e.fake.ndrs[0]["reason_code"] = reason
        cid = polled(e)
        call_now(e, cid)
        token, _ = answered(e, cid)
        said = " ".join(say_text(gather(e, token, 1, SpeechResult="why did the delivery fail")))
        assert vt.line("en", key) in said, reason


def test_the_key_list_is_read_only_after_a_misunderstanding_or_silence() -> None:
    e, _, _ = world()
    cid = polled(e)
    call_now(e, cid)
    token, _ = answered(e, cid)
    first = " ".join(say_text(gather(e, token, 1, SpeechResult="hmm blah blah")))
    assert "Press 1 for morning" in first and "did not catch" in first  # a misunderstanding
    second = " ".join(say_text(gather(e, token, 2)))  # silence
    assert "Press 1 for morning" in second


def test_the_readback_says_yes_or_press_1() -> None:
    e, _, _ = world()
    cid = polled(e)
    call_now(e, cid)
    token, _ = answered(e, cid)
    said = " ".join(say_text(gather(e, token, 1, SpeechResult="tomorrow evening")))
    assert "Say yes, or press 1 to confirm" in said and "Press 2 to choose again" in said
    for lang in LANGS:
        assert "{day}" in vt.TEXT[lang]["readback"] and "1" in vt.TEXT[lang]["readback"]


def test_a_question_asked_while_confirming_is_answered_and_the_slot_read_back_again() -> None:
    e, _, _ = world()
    cid = polled(e)
    call_now(e, cid)
    token, _ = answered(e, cid)
    gather(e, token, 1, SpeechResult="tomorrow evening")
    lines = say_text(gather(e, token, 2, SpeechResult="who is this"))
    assert lines[0] == vt.line("en", "st_who", brand="Wakefit") and "Say yes, or press 1" in lines[-1]
    assert e.fake.applied(AWB) == 0  # still nothing written until a yes


def test_a_model_worded_reply_is_spoken_only_if_it_names_nothing_about_the_order() -> None:
    e, _, _ = world()
    cid = polled(e)
    call_now(e, cid)
    conv, ch = e.app.state.service.conversation(cid), e.app.state.service.calls
    svc = e.app.state.service
    for text, ok in (("Happy to help, which day suits you?", True), ("Your Kurta is on its way", False),
                     ("Please pay 499 rupees", False), ("Thanks Test Person, which day?", False),
                     ("Number 12 on the list", False), ("word " * 25, False)):  # fmt: skip
        assert ch._phone_safe(conv, text) is ok, text
    svc.last_turn[cid] = TurnInfo(("clarify",), ("free",), ("Happy to help, which day suits you?",))
    assert ch._answers(conv, "en", "hmm") == ["Happy to help, which day suits you?"]
    svc.last_turn[cid] = TurnInfo(("clarify",), ("free",), ("Your Kurta costs 499",))  # unsafe: not spoken
    assert ch._answers(conv, "en", "hmm") == []
    svc.last_turn[cid] = TurnInfo(
        ("st_who", "ask_when"),
        ("fixed", "fixed"),
        ("I am the assistant for Wakefit about your Kurta", "When?"),
    )
    assert ch._answers(conv, "en", "") == [
        vt.line("en", "st_who", brand="Wakefit")
    ]  # fixed: the phone sentence, not the chat text


def test_a_free_reply_from_the_model_goes_through_when_replies_are_allowed() -> None:
    class Chatty:
        def classify(self, req: Any) -> Any:
            from app.llm.intent import IntentResult

            return IntentResult(
                intent="other", confidence=0.9, status="ok", text="Happy to help with that.", chat=True
            )  # type: ignore[call-arg]

    s = {
        **EXTRA,
        "calls_enabled": True,
        "public_base_url": BASE,
        "twilio_voice_from": "+1415",
        "calls_allowed_numbers": CUSTOMER,
    }
    e = Env(
        lang="en",
        console_token="desk-secret",
        classifier=Chatty(),
        free_replies=True,
        settings_extra=s,
        whatsapp_sender=Outbox(),
        call_placer=type("P", (), {"place": lambda self, *a: "CA1"})(),
    )
    cid = polled(e)
    call_now(e, cid)
    token, _ = answered(e, cid)
    said = " ".join(say_text(gather(e, token, 1, SpeechResult="tell me a joke")))
    assert "<Say" not in said and "Kurta" not in said and "499" not in said


# ------------------------------------------------------------------ the demo button


def demo_world(**extra: Any) -> tuple[Env, Any, str]:
    e, placer, _ = world(allowed=f"{CUSTOMER},{DEMO}", demo_call_number=DEMO, **extra)
    r = e.http.post("/api/console/demo", headers=DESK)
    assert r.status_code == 200, r.text
    return e, placer, str(r.json()["cases"][0]["case_id"])


def ring(e: Env, cid: str) -> Any:
    return e.http.post(f"/api/console/cases/{cid}/call", headers=DESK)


def test_the_button_rings_the_demo_number_at_once_and_never_the_orders_own_number() -> None:
    e, placer, cid = demo_world()
    e.at = ist(MON, 10, 0)
    r = ring(e, cid)
    assert r.status_code == 200 and r.json() == {"ok": True, "call": "queued"}
    assert [c["to"] for c in placer.calls] == [
        "+91" + DEMO
    ]  # the allowed number, not the made-up one on the order
    assert rows(e, "SELECT via, status FROM calls") == [("demo", "queued")]  # no reminder wait, no 30 minutes
    d = e.http.get(f"/api/console/cases/{cid}", headers=DESK).json()
    assert d["case"]["can_call"] is True and "Call my phone" in e.http.get("/console").text


def test_no_number_in_the_answer_the_logs_the_timeline_or_the_tables(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.DEBUG):
        e, placer, cid = demo_world()
        e.at = ist(MON, 10, 0)
        r = ring(e, cid)
        d = e.http.get(f"/api/console/cases/{cid}", headers=DESK)
    assert DEMO not in r.text and DEMO not in d.text and DEMO not in caplog.text
    assert DEMO not in repr(rows(e, "SELECT * FROM calls")) + repr(rows(e, "SELECT * FROM audit_events"))
    assert DEMO not in repr(Settings(demo_call_number=DEMO, calls_allowed_numbers=DEMO))


def test_a_demo_case_can_be_rung_again_and_nothing_else_can() -> None:
    e, placer, cid = demo_world()
    e.at = ist(MON, 10, 0)
    assert ring(e, cid).status_code == 200
    assert ring(e, cid).status_code == 409 and len(placer.calls) == 1  # still ringing
    token = e.app.state.service.chat_token(cid)
    assert hook(e, f"/api/voice/status/{token}", {"CallStatus": "no-answer"}).status_code == 204
    assert rows(e, "SELECT COUNT(*) FROM handoffs") == [
        (0,)
    ]  # an unanswered demo call does not hand the demo to the desk
    e.at = ist(MON, 10, 5)
    assert ring(e, cid).status_code == 200 and len(placer.calls) == 2  # again
    assert rows(e, "SELECT COUNT(*) FROM calls") == [(1,)] and rows(
        e, "SELECT turns, outcome FROM calls"
    ) == [(0, None)]
    # a real case keeps its one call, and the button is refused for it
    Poller(e.app.state.service, KEY, max_per_run=5).run_once()
    real = str(
        e.app.state.conn.execute(
            "SELECT k.id FROM cases k JOIN ndr_events n ON n.ndr_id = k.ndr_id WHERE n.shipment_awb NOT LIKE 'DEMO%'"
        ).fetchone()[0]
    )
    assert ring(e, real).status_code == 400 and len(placer.calls) == 2


def test_a_demo_call_obeys_stop_and_the_night() -> None:
    e, placer, cid = demo_world()
    e.at = ist(MON, 10, 0)
    e.app.state.service.handle(cid, "STOP")
    r = ring(e, cid)
    assert r.status_code == 409 and "STOP" in r.text and placer.calls == []
    e2, p2, c2 = demo_world()
    for hour in (21, 23, 3, 8):
        e2.at = ist(MON, hour, 30 if hour == 8 else 0)
        r2 = ring(e2, c2)
        assert r2.status_code == 409 and "21:00 and 09:00" in r2.text
    assert p2.calls == []
    e2.at = ist(MON, 9, 0)
    assert ring(e2, c2).status_code == 200 and len(p2.calls) == 1


def test_the_demo_number_must_be_on_the_allowed_list_and_calls_must_be_on() -> None:
    e, placer, _ = world(allowed=CUSTOMER, demo_call_number=DEMO)  # the demo number is not allowed
    cid = str(e.http.post("/api/console/demo", headers=DESK).json()["cases"][0]["case_id"])
    e.at = ist(MON, 10, 0)
    r = ring(e, cid)
    assert r.status_code == 409 and "CALLS_ALLOWED_NUMBERS" in r.text and placer.calls == []
    assert e.http.get(f"/api/console/cases/{cid}", headers=DESK).json()["case"]["can_call"] is False
    off = Env(lang="en", console_token="desk-secret")
    c2 = str(off.http.post("/api/console/demo", headers=DESK).json()["cases"][0]["case_id"])
    assert off.http.post(f"/api/console/cases/{c2}/call", headers=DESK).status_code == 404
    assert Settings(calls_enabled=True, demo_call_number=DEMO).demo_call_ready() is False


def test_the_demo_call_runs_like_any_call_and_can_book() -> None:
    e, _, cid = demo_world()
    e.at = ist(MON, 10, 0)
    ring(e, cid)
    token, xml = answered(e, cid)
    assert "automated assistant" in " ".join(say_text(xml))
    gather(e, token, 1, Digits="3")
    done = " ".join(say_text(gather(e, token, 2, Digits="1")))
    assert "booked" in done and rows(e, "SELECT outcome FROM calls") == [("booked",)]


# ------------------------------------------------------------------ trial mode: unsigned, but with the call's own secret


def trial_world() -> tuple[Env, Any, str, str]:
    e, placer, _ = world(calls_trial_mode=True)
    cid = polled(e)
    call_now(e, cid)
    answer_url = placer.calls[0]["answer"]
    assert "?k=" in answer_url and "?k=" in placer.calls[0]["status"]
    secret = answer_url.split("?k=")[1]
    return e, placer, cid, secret


def unsigned(e: Env, path: str, secret: str | None, **params: str) -> Any:
    q = f"?k={secret}" if secret is not None else ""
    return e.http.post(path + q, data={"AccountSid": SID, "CallSid": "CA0001", **params})


def test_trial_mode_off_means_an_unsigned_request_is_refused_even_with_every_detail_right() -> None:
    e, placer, _ = world()  # trial mode off (the default)
    cid = polled(e)
    call_now(e, cid)
    token = e.app.state.service.chat_token(cid)
    assert "?k=" not in placer.calls[0]["answer"]  # no secret is even made
    for path in (f"/api/voice/answer/{token}", f"/api/voice/gather/{token}/1", f"/api/voice/status/{token}"):
        assert unsigned(e, path, "anything", Digits="9", CallStatus="busy").status_code == 403
        assert unsigned(e, path, None, Digits="9").status_code == 403
    assert rows(e, "SELECT COUNT(*) FROM opt_outs") == [(0,)] and rows(e, "SELECT status FROM calls") == [
        ("queued",)
    ]
    assert Settings().calls_trial_mode is False


def test_in_trial_mode_the_secret_the_account_and_the_call_id_must_all_match() -> None:
    e, _, cid, secret = trial_world()
    token = e.app.state.service.chat_token(cid)
    path = f"/api/voice/answer/{token}"
    assert unsigned(e, path, secret).status_code == 200  # all three right
    assert unsigned(e, path, "wrong-secret").status_code == 403
    assert unsigned(e, path, None).status_code == 403
    assert unsigned(e, path, secret[:-1]).status_code == 403
    assert (
        e.http.post(f"{path}?k={secret}", data={"AccountSid": "ACother", "CallSid": "CA0001"}).status_code
        == 403
    )
    assert (
        e.http.post(f"{path}?k={secret}", data={"AccountSid": SID, "CallSid": "CAsomeoneelse"}).status_code
        == 403
    )
    assert e.http.post(f"{path}?k={secret}", data={"CallSid": "CA0001"}).status_code == 403
    token2 = "not-a-case.abc"
    assert unsigned(e, f"/api/voice/answer/{token2}", secret).status_code in (403, 404)
    assert ("call", "unsigned_trial_accepted") in rows(e, "SELECT node, decision FROM audit_events")


def test_the_secret_is_per_call_and_only_its_hash_is_kept() -> None:
    e, _, cid, secret = trial_world()
    dump = repr(rows(e, "SELECT * FROM calls")) + repr(rows(e, "SELECT * FROM audit_events"))
    assert secret not in dump and len(secret) >= 24
    e2, _, _, secret2 = trial_world()
    assert secret != secret2


def test_the_secret_dies_with_the_call() -> None:
    e, _, cid, secret = trial_world()
    token = e.app.state.service.chat_token(cid)
    assert unsigned(e, f"/api/voice/answer/{token}", secret).status_code == 200
    gather_url = unsigned(e, f"/api/voice/gather/{token}/1", secret, Digits="0")  # a person: the call ends
    assert gather_url.status_code == 200 and "<Hangup/>" in gather_url.text
    assert rows(e, "SELECT secret_hash FROM calls") == [(None,)]
    assert (
        unsigned(e, f"/api/voice/answer/{token}", secret).status_code == 403
    )  # the same secret, after the end
    e2, _, cid2, secret2 = trial_world()
    t2 = e2.app.state.service.chat_token(cid2)
    assert unsigned(e2, f"/api/voice/status/{t2}", secret2, CallStatus="no-answer").status_code == 204
    assert (
        unsigned(e2, f"/api/voice/status/{t2}", secret2, CallStatus="no-answer").status_code == 403
    )  # ended by Twilio
    assert rows(e2, "SELECT secret_hash FROM calls") == [(None,)]


def test_the_gather_links_carry_the_secret_so_a_whole_unsigned_call_works() -> None:
    e, _, cid, secret = trial_world()
    token = e.app.state.service.chat_token(cid)
    xml = unsigned(e, f"/api/voice/answer/{token}", secret).text
    assert f"/api/voice/gather/{token}/1?k={secret}" in xml.replace("&amp;", "&")
    xml2 = unsigned(e, f"/api/voice/gather/{token}/1", secret, Digits="2").text
    assert f"/gather/{token}/2?k={secret}" in xml2
    done = unsigned(e, f"/api/voice/gather/{token}/2", secret, Digits="1")
    assert "booked" in done.text and e.fake.applied(AWB) == 1


def test_a_wrong_signature_is_refused_in_trial_mode_even_with_the_secret() -> None:
    e, _, cid, secret = trial_world()
    token = e.app.state.service.chat_token(cid)
    path = f"/api/voice/answer/{token}"
    bad = e.http.post(
        f"{path}?k={secret}",
        data={"AccountSid": SID, "CallSid": "CA0001"},
        headers={"X-Twilio-Signature": "AAAA"},
    )
    assert bad.status_code == 403
    assert rows(e, "SELECT COUNT(*) FROM audit_events WHERE decision = 'unsigned_trial_accepted'") == [(0,)]


def test_whatsapp_stays_strict_in_trial_mode() -> None:
    e, _, _, _ = trial_world()
    assert (
        e.http.post(
            "/api/whatsapp/twilio", data={"MessageSid": "S", "From": "whatsapp:+1", "Body": "hi"}
        ).status_code
        == 403
    )
    assert (
        e.http.post(
            "/api/whatsapp/status", data={"MessageSid": "S", "MessageStatus": "failed", "To": "whatsapp:+1"}
        ).status_code
        == 403
    )
    assert inbound(e, "hi", sid="SM1").status_code == 200  # a properly signed one still works


# ------------------------------------------------------------------ trial mode sends only four fields


def test_trial_mode_sends_only_to_from_url_and_statuscallback() -> None:
    sent: list[str] = []

    def post(url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
        sent.append(body.decode())
        return 201, b'{"sid": "CA1"}'

    TwilioCaller("ACs", "t", "+1415", post=post, trial=True).place(
        "+919000000000", "https://x/a", "https://x/s", True
    )
    TwilioCaller("ACs", "t", "+1415", post=post, trial=False).place(
        "+919000000000", "https://x/a", "https://x/s", True
    )
    keys = lambda body: sorted(p.split("=")[0] for p in body.split("&"))  # noqa: E731
    assert keys(sent[0]) == ["From", "StatusCallback", "To", "Url"]
    assert "MachineDetection" in keys(sent[1]) and "Timeout" in keys(sent[1])


def test_a_refusal_logs_twilios_error_code_and_never_the_number(caplog: pytest.LogCaptureFixture) -> None:
    def post(url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
        return (
            400,
            b'{"code": 21608, "message": "The number +919000000000 is unverified. Trial accounts cannot call it."}',
        )

    c = TwilioCaller("ACs", "t", "+1415", post=post, trial=True)
    with pytest.raises(CallFailed) as err:
        c.place("+919000000000", "u", "s", False)
    assert (
        "21608" in str(err.value)
        and "9000000000" not in str(err.value)
        and "unverified" not in str(err.value)
    )

    class Refusing:
        def place(self, *a: Any) -> str:
            return c.place(*a)

    with caplog.at_level(logging.DEBUG):
        e, _, _ = world(placer=Refusing(), calls_trial_mode=True)  # type: ignore[arg-type]
        polled(e)
        run(e, 10, 31)
        run(e, 11, 2)
    assert "21608" in caplog.text and "9000000000" not in caplog.text and "unverified" not in caplog.text
    audit = repr(rows(e, "SELECT safe_details_json FROM audit_events WHERE node = 'call'"))
    assert "21608" in audit and "9000000000" not in audit
    assert rows(e, "SELECT reason FROM handoffs") == [("call_failed",)]


def test_the_new_settings_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CALLS_TRIAL_MODE", "true")
    monkeypatch.setenv("DEMO_CALL_NUMBER", "+91 98765 43210")
    s = Settings.from_env()
    assert s.calls_trial_mode is True and s.demo_call_number == "+91 98765 43210" and "98765" not in repr(s)
    monkeypatch.delenv("CALLS_TRIAL_MODE")
    assert Settings.from_env().calls_trial_mode is False
    assert KEY and timedelta and ist
