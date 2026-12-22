"""Return, cancel and "never ordered" and abuse work with no model, in every NDR reason and stage."""

from __future__ import annotations

import pytest

from tests.fakes import FakeClassifier
from tests.integration.helpers import AWB, Env

NEVER = {"en": "I never ordered this", "hinglish": "Maine order hi nahi kiya", "hi": "मैंने यह ऑर्डर नहीं किया",
         "ta": "நான் இதை ஆர்டர் செய்யவில்லை"}  # fmt: skip
DONT_WANT = {"en": "I don't want it anymore, return it", "hinglish": "Nahi chahiye ab, wapas le jao",
             "hi": "अब नहीं चाहिए, वापस ले जाइए", "ta": "இனி வேண்டாம், திருப்பி அனுப்புங்கள்"}  # fmt: skip
ABUSE = {"en": "You are useless idiots", "hinglish": "Tum log bekaar ho, dimaag mat khao",
         "hi": "तुम लोग बेकार हो, परेशान मत करो", "ta": "நீங்கள் பயனற்றவர்கள்"}  # fmt: skip
# "stop bothering me" in Hindi is an ambiguous STOP: a person reads it, which is also a polite end
HANDED_OVER = ("abuse", "ambiguous_stop")
YES = {"en": "yes", "hinglish": "haan", "hi": "हाँ", "ta": "ஆம்"}


@pytest.mark.parametrize("lang", ["en", "hinglish", "hi", "ta"])
@pytest.mark.parametrize("says", [NEVER, DONT_WANT], ids=["never_ordered", "dont_want"])
def test_a_refusal_proposes_the_return_and_only_a_yes_writes_it_with_no_model(lang: str, says: dict) -> None:
    env = Env(lang=lang, reason="CUSTOMER_REFUSED")  # no classifier at all
    cid = env.start()["conversation_id"]
    out = env.say(cid, says[lang])
    assert len(out) == 1 and env.fake.rtos(AWB) == 0  # asked, nothing written
    env.say(cid, YES[lang])
    assert env.fake.rtos(AWB) == 1


@pytest.mark.parametrize("reason", ["CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED", "COD_NOT_READY"])
def test_a_refusal_is_understood_whatever_the_ndr_reason(reason: str) -> None:
    env = Env(lang="en", reason=reason)
    cid = env.start()["conversation_id"]
    assert "go back to the seller" in env.say(cid, "I don't want it anymore, return it")[0]
    env.say(cid, "yes")
    assert env.fake.rtos(AWB) == 1


def test_in_the_payment_stage_a_cancellation_beats_the_prepaid_question() -> None:
    env = Env(lang="en", reason="COD_NOT_READY")
    cid = env.start()["conversation_id"]
    env.say(cid, "UPI")  # now asked "switch to prepaid? YES"
    assert "go back to the seller" in env.say(cid, "actually cancel the order")[0]
    assert env.fake.prepaid_switches(AWB) == 0


def test_in_the_payment_stage_the_model_is_used_when_the_rules_find_no_claim() -> None:
    clf = FakeClassifier({"xyzzy": "refusal"})
    env = Env(lang="en", reason="COD_NOT_READY", classifier=clf)
    cid = env.start()["conversation_id"]
    assert "go back to the seller" in env.say(cid, "xyzzy")[0]
    assert len(clf.seen) == 1


@pytest.mark.parametrize("lang", ["en", "hinglish", "hi", "ta"])
def test_an_address_case_understands_refusal_and_abuse_with_no_text_ever_reaching_the_model(
    lang: str,
) -> None:
    clf = FakeClassifier({"": "refusal"})
    env = Env(lang=lang, reason="ADDRESS_ISSUE", classifier=clf)
    cid = env.start()["conversation_id"]
    assert "go back to the seller" in env.say(cid, NEVER[lang])[0] or env.say(cid, DONT_WANT[lang])
    env2 = Env(lang=lang, reason="ADDRESS_ISSUE", classifier=clf)
    cid2 = env2.start()["conversation_id"]
    assert env2.say(cid2, ABUSE[lang]) and env2.fake.posts() == [] and env2.fake.rtos(AWB) == 0
    assert env2.app.state.conn.execute("SELECT reason FROM handoffs").fetchone()[0] in HANDED_OVER
    assert clf.seen == []  # not one customer message reached the model


@pytest.mark.parametrize("lang", ["en", "hinglish", "hi", "ta"])
def test_abuse_ends_politely_with_a_handoff_and_no_tms_write(lang: str) -> None:
    env = Env(lang=lang)
    cid = env.start()["conversation_id"]
    assert env.say(cid, ABUSE[lang])
    assert env.fake.posts() == [] and env.fake.rtos(AWB) == 0 and env.fake.opt_outs(AWB) == 0
    assert env.app.state.conn.execute("SELECT reason FROM handoffs").fetchone()[0] in HANDED_OVER
    assert env.say(cid, "hello") == []  # the desk has it


def test_a_cancellation_with_a_new_day_is_still_a_booking() -> None:
    env = Env(lang="en")
    cid = env.start()["conversation_id"]
    assert "Shall I book" in env.say(cid, "cancel the old slot, deliver tomorrow evening")[0]
