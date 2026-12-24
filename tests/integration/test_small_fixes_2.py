"""Three small fixes, each by its cause: a discount-only message, Tamil small talk, a plain address."""

from __future__ import annotations

import pytest

from app.agent.resolve.smalltalk import detect_smalltalk
from app.messages.templates import render
from tests.integration.helpers import AWB, Env

DISCOUNT = {"en": "can I get a discount?", "hinglish": "kya mujhe discount milega", "hi": "छूट मिलेगी क्या",
            "ta": "தள்ளுபடி கிடைக்குமா"}  # fmt: skip


# ------------------------------------------------------------------ a discount-only message


@pytest.mark.parametrize("lang", ["en", "hinglish", "hi", "ta"])
def test_a_discount_only_message_never_offers_online_payment_it_offers_a_day_or_a_return(lang: str) -> None:
    e = Env(lang=lang, reason="COD_NOT_READY")
    cid = e.start()["conversation_id"]
    out = e.say(cid, DISCOUNT[lang])
    assert len(out) == 2 and out[1] == render("offer_options", lang), out  # declined, then a day or a return
    assert render("offer_prepaid", lang) not in out and "prepaid" not in " ".join(out).lower()
    assert e.fake.prepaid_switches(AWB) == 0 and e.fake.posts() == []


def test_after_that_a_new_day_or_a_return_both_work_and_prepaid_is_no_longer_pending() -> None:
    e = Env(lang="en", reason="COD_NOT_READY")
    cid = e.start()["conversation_id"]
    e.say(cid, "can I get a discount?")
    assert "Shall I book" in e.say(cid, "tomorrow evening")[0]
    f = Env(lang="en", reason="COD_NOT_READY")
    c2 = f.start()["conversation_id"]
    f.say(c2, "can I get a discount?")
    assert "go back to the seller" in " ".join(f.say(c2, "return it"))
    g = Env(lang="en", reason="COD_NOT_READY")
    c3 = g.start()["conversation_id"]
    g.say(c3, "free delivery?")
    g.say(c3, "yes")  # a bare yes is not "yes, switch me to prepaid": nothing was offered
    assert g.fake.prepaid_switches(AWB) == 0


def test_discount_in_the_other_reasons_also_declines_then_offers_a_day_or_a_return() -> None:
    for reason in ("CUSTOMER_NOT_REACHABLE", "CUSTOMER_REFUSED"):
        e = Env(lang="en", reason=reason)
        out = e.say(e.start()["conversation_id"], "free delivery please?")
        assert out[0].startswith("Sorry, I can't arrange that") and out[-1] == render("offer_options", "en")


def test_a_refund_request_is_still_not_a_discount_and_never_offers_a_return() -> None:
    e = Env(lang="en", reason="CUSTOMER_REFUSED")
    out = " ".join(e.say(e.start()["conversation_id"], "I want a refund please"))
    assert "Which day and time slot" in out and "return" not in out.lower()


def test_a_discount_with_an_explicit_wish_to_pay_online_still_goes_to_prepaid() -> None:
    e = Env(lang="en", reason="COD_NOT_READY")
    out = " ".join(e.say(e.start()["conversation_id"], "give me a discount and I will pay online"))
    assert "can't arrange that here" in out and "prepaid" in out


# ------------------------------------------------------------------ Tamil small talk


@pytest.mark.parametrize(
    "text",
    [
        "இது என்னுடையது இல்லை",  # "this is not mine"
        "இது என்னுடைய பார்சல் அல்ல",  # "this is not my parcel"
        "இது என் பார்சல் இல்லை",
        "நான் இதை வாங்கவில்லை",  # "I did not buy this"
        "நான் ஆர்டர் செய்யவில்லை",
        "இந்த ஆர்டர் என்னுடையது இல்லை",
        "இது உண்மையான ஆர்டர் இல்லை",  # "this is not a real order": says "real", is not a scam question
        "not my parcel",
        "I didn't buy it",
    ],
)
def test_a_denial_that_the_order_is_theirs_is_not_small_talk(text: str) -> None:
    assert detect_smalltalk(text)[0] == "none", text


@pytest.mark.parametrize(
    ("text", "kind"),
    [("இது என்ன?", "who"), ("இது என்ன", "who"), ("நீங்கள் யார்?", "who"), ("இது உண்மையா?", "scam"),
     ("நீங்கள் ரோபோவா?", "bot"), ("இது மோசடியா?", "scam"), ("வணக்கம்", "hello")],
)  # fmt: skip
def test_the_real_tamil_questions_still_work(text: str, kind: str) -> None:
    assert detect_smalltalk(text)[0] == kind, text


def test_a_tamil_denial_gets_no_small_talk_reply() -> None:
    e = Env(lang="ta")
    out = " ".join(e.say(e.start()["conversation_id"], "இது என்னுடையது இல்லை"))
    assert render("st_who", "ta", brand="Wakefit", item="Kurta") not in out and "தானியங்கி" not in out


# ------------------------------------------------------------------ an address with no road word


@pytest.mark.parametrize(
    "text", ["22 Palm Grove", "Flat 7 Green Meadows", "14 Rose Villa", "7B Lotus Court Apartments"]
)
def test_after_we_ask_for_an_address_a_house_number_and_a_name_is_taken_as_the_address(text: str) -> None:
    e = Env(lang="en", reason="ADDRESS_ISSUE")
    e.fake.ndrs[0]["courier_remark"] = "Address incomplete, house number missing"
    cid = e.start()["conversation_id"]
    e.say(cid, "No")  # we ask for the address
    out = " ".join(e.say(cid, text + ", Bengaluru, 560038"))
    assert "Reply YES" in out and text.split(",")[0] in out, out  # shown back to be confirmed
    only = Env(lang="en", reason="ADDRESS_ISSUE")
    only.fake.ndrs[0]["courier_remark"] = "Address incomplete, house number missing"
    c2 = only.start()["conversation_id"]
    only.say(c2, "No")
    out2 = " ".join(only.say(c2, text))  # just the house number and the name, nothing else
    assert "house or flat number" not in out2 and "Reply YES" in out2 and text in out2, out2


def test_the_same_words_are_not_an_address_when_we_did_not_ask() -> None:
    e = Env(lang="en")  # not an address case, and no address was asked for
    cid = e.start()["conversation_id"]
    out = " ".join(e.say(cid, "22 Palm Grove"))
    assert "Reply YES" not in out and e.app.state.conn.execute(
        "SELECT COUNT(*) FROM pii_addresses WHERE source = 'typed'"
    ).fetchone() == (0,)


@pytest.mark.parametrize("text", ["5 pm tomorrow", "3 days", "2 baje", "22 tarikh ko", "10 minutes"])
def test_a_time_or_a_duration_after_we_ask_for_the_address_is_not_taken_as_one(text: str) -> None:
    e = Env(lang="en", reason="ADDRESS_ISSUE")
    c = e.start()["conversation_id"]
    e.say(c, "No")
    e.say(c, text)
    typed = e.app.state.conn.execute(
        "SELECT line1 FROM pii_addresses WHERE source = 'typed' AND line1 IS NOT NULL"
    )
    assert typed.fetchall() == []
