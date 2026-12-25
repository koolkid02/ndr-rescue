"""The Twilio WhatsApp sandbox adapter: off unless configured, a signed webhook, an immediate acknowledgement,
no duplicates, a tester's number linked to a demo case (stored only in the PII table), voice notes and
location pins answered with fixed text, and no keys, numbers or coordinates in logs."""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
from typing import Any

import pytest
from starlette.background import BackgroundTasks

from tests.fakes import ScriptedModel
from tests.integration.helpers import Env

SID, TOKEN = "ACtest0000000000000000000000000000", "twilio-auth-secret-token"
FROM = "whatsapp:+14155238886"
URL = "https://ndr.example.test/api/whatsapp/twilio"
PHONE = "whatsapp:+919812345678"
EXTRA = {
    "twilio_account_sid": SID, "twilio_auth_token": TOKEN,
    "twilio_whatsapp_from": FROM, "twilio_webhook_url": URL,
}  # fmt: skip


class Outbox:
    """Stands in for Twilio's REST API: records what would be sent, to whom."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def send(self, to: str, text: str) -> None:
        self.sent.append((to, text))

    def texts(self) -> list[str]:
        return [t for _, t in self.sent]


def sign(params: dict[str, str], token: str = TOKEN, url: str = URL) -> str:
    """Twilio's documented scheme, written out again here so the test does not trust the code under test."""
    data = url + "".join(k + params[k] for k in sorted(params))
    return base64.b64encode(hmac.new(token.encode(), data.encode(), hashlib.sha1).digest()).decode()


def world(**kw: Any) -> tuple[Env, Outbox]:
    out = Outbox()
    return Env(lang="en", settings_extra=EXTRA, whatsapp_sender=out, console_token="desk", **kw), out


def inbound(e: Env, body: str = "", sid: str = "SM1", phone: str = PHONE, **extra: str):  # type: ignore[no-untyped-def]
    params = {"MessageSid": sid, "From": phone, "To": FROM, "Body": body, "NumMedia": "0", **extra}
    return e.http.post("/api/whatsapp/twilio", data=params, headers={"X-Twilio-Signature": sign(params)})


# ------------------------------------------------------------------ off unless configured, signed


def test_it_is_off_unless_every_setting_is_present() -> None:
    assert Env(lang="en").http.post("/api/whatsapp/twilio", data={"Body": "hi"}).status_code == 404
    partial = {**EXTRA, "twilio_webhook_url": ""}
    e = Env(lang="en", settings_extra=partial)
    assert e.http.post("/api/whatsapp/twilio", data={"Body": "hi"}).status_code == 404


def test_a_missing_or_wrong_signature_is_refused_and_nothing_happens() -> None:
    e, out = world()
    params = {"MessageSid": "SM9", "From": PHONE, "Body": "kal shaam", "NumMedia": "0"}
    assert e.http.post("/api/whatsapp/twilio", data=params).status_code == 403
    bad = e.http.post(
        "/api/whatsapp/twilio", data=params, headers={"X-Twilio-Signature": sign(params, token="x")}
    )
    assert bad.status_code == 403
    tampered = e.http.post(
        "/api/whatsapp/twilio", data={**params, "Body": "yes"}, headers={"X-Twilio-Signature": sign(params)}
    )
    assert tampered.status_code == 403
    assert out.sent == [] and e.app.state.conn.execute("SELECT COUNT(*) FROM cases").fetchone() == (0,)


def test_a_signed_message_is_acknowledged_at_once_and_the_reply_is_sent_afterwards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    e, out = world()
    held: list[Any] = []
    monkeypatch.setattr(BackgroundTasks, "add_task", lambda self, fn, *a, **k: held.append((fn, a, k)))
    r = inbound(e, "hello")
    assert r.status_code == 200 and r.text == "<Response/>" and "xml" in r.headers["content-type"]
    assert out.sent == [] and len(held) == 1  # nothing was sent before the answer went back to Twilio
    fn, a, k = held[0]
    fn(*a, **k)  # the work Twilio does not wait for
    assert out.sent


# ------------------------------------------------------------------ a tester's number and a demo case


def test_a_new_number_gets_a_labelled_demo_case_and_the_opening() -> None:
    e, out = world()
    inbound(e, "hi")
    assert len(out.sent) == 1 and out.sent[0][0] == PHONE and "(DEMO)" in out.sent[0][1]
    awb = e.app.state.conn.execute(
        "SELECT n.shipment_awb FROM cases c JOIN ndr_events n ON n.ndr_id = c.ndr_id"
    )
    assert awb.fetchone()[0].startswith("DEMO")
    assert e.fake.requests == []  # the configured TMS was never touched


def test_the_chat_runs_the_real_agent_and_books_on_the_sample_tms() -> None:
    e, out = world()
    inbound(e, "hi", sid="SM1")
    inbound(e, "kal shaam", sid="SM2")
    inbound(e, "yes", sid="SM3")
    assert "Shall I book" in " ".join(out.texts()) or "Confirm karne" in " ".join(out.texts())
    assert "book ho gayi" in out.texts()[-1] or "booked" in out.texts()[-1].lower()
    assert e.app.state.conn.execute("SELECT outcome FROM cases").fetchone() == ("reattempt",)


def test_the_number_is_stored_in_the_pii_table_only() -> None:
    e, _out = world()
    inbound(e, "hi")
    conn = e.app.state.conn
    assert conn.execute("SELECT phone FROM pii_channel_links").fetchall() == [(PHONE,)]
    digits = "919812345678"
    for table in (
        "messages",
        "audit_events",
        "cases",
        "entities",
        "handoffs",
        "tms_writes",
        "llm_calls",
        "ndr_events",
        "shipments",
    ):
        dump = repr(conn.execute(f"SELECT * FROM {table}").fetchall())
        assert digits not in dump, table


def test_the_number_never_reaches_a_log(caplog: pytest.LogCaptureFixture) -> None:
    e, _out = world()
    with caplog.at_level(logging.DEBUG):
        inbound(e, "hi")
        inbound(e, "kal shaam", sid="SM2")
        inbound(e, "x" * 5, sid="SM3", Latitude="12.9716", Longitude="77.5946")
    text = caplog.text
    assert "919812345678" not in text and TOKEN not in text and SID not in text and "12.9716" not in text


def test_the_word_demo_starts_a_fresh_demo_case_for_the_same_number() -> None:
    e, out = world()
    inbound(e, "hi", sid="SM1")
    inbound(e, "demo", sid="SM2")
    assert e.app.state.conn.execute("SELECT COUNT(*) FROM cases").fetchone() == (2,)
    assert len(out.sent) == 2 and "(DEMO)" in out.sent[1][1]


# ------------------------------------------------------------------ duplicates, voice notes, pins


def test_a_duplicate_message_id_is_ignored() -> None:
    e, out = world()
    inbound(e, "hi", sid="SM1")
    inbound(e, "kal shaam", sid="SM2")
    before = list(out.sent)
    inbound(e, "kal shaam", sid="SM2")  # Twilio delivers the same message again
    assert out.sent == before
    assert e.app.state.conn.execute("SELECT COUNT(*) FROM messages WHERE sender = 'customer'").fetchone() == (
        1,
    )


def test_a_voice_note_gets_a_fixed_please_type_reply_and_never_reaches_the_model() -> None:
    model = ScriptedModel("x", chat=True)
    e, out = world(classifier=model)
    inbound(e, "hi", sid="SM1")
    n = len(out.sent)
    inbound(
        e, "", sid="SM2", NumMedia="1", MediaContentType0="audio/ogg", MediaUrl0="https://api.twilio.com/m/1"
    )
    assert len(out.sent) == n + 1 and "type" in out.sent[-1][1].lower()
    assert model.seen == []
    assert e.app.state.conn.execute("SELECT COUNT(*) FROM messages WHERE sender = 'customer'").fetchone() == (
        0,
    )
    inbound(
        e, "caption", sid="SM3", NumMedia="1", MediaContentType0="image/jpeg"
    )  # any file: the same answer
    assert "type" in out.sent[-1][1].lower() and model.seen == []


def test_a_location_pin_asks_for_the_written_address_and_keeps_no_coordinates() -> None:
    e, out = world()
    inbound(e, "hi", sid="SM1")
    inbound(e, "", sid="SM2", Latitude="12.9716", Longitude="77.5946", Address="Some Place", Label="Home")
    assert "address" in out.sent[-1][1].lower() and "pincode" in out.sent[-1][1].lower()
    conn = e.app.state.conn
    for table in (
        "messages",
        "audit_events",
        "pii_messages",
        "pii_addresses",
        "entities",
        "pii_channel_links",
    ):
        dump = repr(conn.execute(f"SELECT * FROM {table}").fetchall())
        assert "12.9716" not in dump and "77.5946" not in dump and "Some Place" not in dump, table


def test_stop_over_whatsapp_opts_out_with_one_acknowledgement_and_then_silence() -> None:
    e, out = world()
    inbound(e, "hi", sid="SM1")
    inbound(e, "STOP", sid="SM2")
    assert len(out.sent) == 2 and e.app.state.conn.execute("SELECT COUNT(*) FROM opt_outs").fetchone() == (1,)
    inbound(e, "kal shaam", sid="SM3")
    assert len(out.sent) == 2


def test_a_desk_reply_is_pushed_to_the_linked_whatsapp_number() -> None:
    e, out = world()
    inbound(e, "hi", sid="SM1")
    cid = e.app.state.conn.execute("SELECT id FROM cases").fetchone()[0]
    h = {"Authorization": "Bearer desk", "X-Desk-User": "asha"}
    e.http.post(f"/api/console/cases/{cid}/takeover", headers=h)
    e.http.post(
        f"/api/console/cases/{cid}/reply", json={"text": "Hello, this is the delivery desk."}, headers=h
    )
    assert out.sent[-1] == (PHONE, "Hello, this is the delivery desk.")


def test_a_lost_conversation_after_a_restart_starts_a_new_demo_case() -> None:
    e, out = world()
    inbound(e, "hi", sid="SM1")
    e.app.state.service._rt.conversations.clear()
    inbound(e, "kal shaam", sid="SM2")
    assert "(DEMO)" in out.sent[-1][1] and e.app.state.conn.execute(
        "SELECT COUNT(*) FROM cases"
    ).fetchone() == (2,)


# ------------------------------------------------------------------ the sender and the settings


def test_settings_read_the_keys_from_the_environment_and_never_show_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.config import Settings

    for k, v in (("TWILIO_ACCOUNT_SID", SID), ("TWILIO_AUTH_TOKEN", TOKEN), ("TWILIO_WHATSAPP_FROM", FROM),
                 ("TWILIO_WEBHOOK_URL", URL)):  # fmt: skip
        monkeypatch.setenv(k, v)
    s = Settings.from_env()
    assert s.whatsapp_enabled and TOKEN not in repr(s) and SID not in repr(s) and FROM not in repr(s)


def test_the_twilio_sender_posts_to_the_messages_api_with_basic_auth_and_never_logs_the_secret(
    caplog: pytest.LogCaptureFixture,
) -> None:
    from app.chat.whatsapp import TwilioSender

    calls: list[tuple[str, dict[str, str], bytes]] = []

    def post(url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, bytes, str]:
        calls.append((url, headers, body))
        return (500, b"{}", "") if len(calls) == 1 else (201, b"{}", "")

    s = TwilioSender(SID, TOKEN, "+14155238886", post=post, sleep=lambda _s: None)  # the prefix is added
    with caplog.at_level(logging.DEBUG):
        s.send(PHONE, "Hello there")
    assert len(calls) == 2  # one retry after a 5xx
    url, headers, body = calls[0]
    assert url == f"https://api.twilio.com/2010-04-01/Accounts/{SID}/Messages.json"
    assert headers["Authorization"] == "Basic " + base64.b64encode(f"{SID}:{TOKEN}".encode()).decode()
    assert b"To=whatsapp%3A%2B919812345678" in body and b"From=whatsapp%3A%2B14155238886" in body
    assert TOKEN not in caplog.text and "919812345678" not in caplog.text
    assert TOKEN not in repr(s)


def test_the_eval_hooks_behave_exactly_as_before_with_the_adapter_on() -> None:
    e, out = world()
    start = e.start()
    assert set(start) == {"conversation_id", "messages"} and start["messages"][0]["text"]
    reply = e.say(start["conversation_id"], "tomorrow evening")
    assert (
        "Shall I book" in reply[0]
        and e.say(start["conversation_id"], "yes")
        and e.fake.applied("DLVHOOK0001") == 1
    )
    assert out.sent == []  # the hooks never send through WhatsApp


# ------------------------------------------------------------------ one message per turn, paced, 429 retried


def test_all_the_replies_of_one_turn_go_out_as_one_message() -> None:
    e, out = world()
    inbound(e, "hi", sid="SM1")
    n = len(out.sent)
    inbound(e, "can I get a discount?", sid="SM2")  # two replies: the decline and the options
    assert len(out.sent) == n + 1
    assert "\n\n" in out.sent[-1][1] and "can't arrange that" in out.sent[-1][1]


def test_a_very_long_turn_is_split_only_at_a_reply_boundary() -> None:
    from app.chat.whatsapp import chunks

    assert chunks(["a", "b", "c"]) == ["a\n\nb\n\nc"]
    long = ["x" * 1000, "y" * 1000]
    assert chunks(long) == long


class Pace:
    def __init__(self, statuses: list[tuple[int, str]]) -> None:
        self.t, self.stamps, self.statuses, self.sleeps = 0.0, [], statuses, []

    def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self.t += s

    def post(self, url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, bytes, str]:
        self.stamps.append(self.t)
        code, after = self.statuses.pop(0) if self.statuses else (201, "")
        return code, b"{}", after


def sender(p: Pace):  # type: ignore[no-untyped-def]
    from app.chat.whatsapp import TwilioSender

    return TwilioSender(SID, TOKEN, FROM, post=p.post, sleep=p.sleep, clock=lambda: p.t)


def test_two_messages_are_at_least_three_seconds_apart() -> None:
    p = Pace([])
    s = sender(p)
    for i in range(3):
        s.send(PHONE, f"m{i}")
    assert [b - a for a, b in zip(p.stamps, p.stamps[1:], strict=False)] == [3.0, 3.0]
    p.t += 10  # a long quiet spell: no extra wait
    s.send(PHONE, "later")
    assert p.stamps[-1] - p.stamps[-2] == 10.0 and p.sleeps == [3.0, 3.0]


def test_on_429_it_waits_as_told_and_retries_the_same_message() -> None:
    p = Pace([(429, "7"), (429, ""), (201, "")])
    sender(p).send(PHONE, "hello")
    assert len(p.stamps) == 3
    assert 7.0 in p.sleeps and 5.0 in p.sleeps  # the header, then a short default
    assert all(b - a >= 3.0 for a, b in zip(p.stamps, p.stamps[1:], strict=False))


def test_a_429_that_never_clears_gives_up_after_four_tries_and_a_huge_wait_is_capped() -> None:
    from app.chat.whatsapp import SendFailed

    p = Pace([(429, "9999")] * 4)
    with pytest.raises(SendFailed, match="429"):
        sender(p).send(PHONE, "hello")
    assert len(p.stamps) == 4 and max(p.sleeps) == 60.0


def test_a_client_error_is_not_retried() -> None:
    from app.chat.whatsapp import SendFailed

    p = Pace([(400, "")])
    with pytest.raises(SendFailed):
        sender(p).send(PHONE, "hello")
    assert len(p.stamps) == 1
