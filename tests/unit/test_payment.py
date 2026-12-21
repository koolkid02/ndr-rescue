"""Payment talk is recognised locally in English, Hinglish, Hindi and Tamil; Telugu and Kannada are cases for
a native speaker. The verdict only starts the prepaid flow: it never writes anything by itself."""

from __future__ import annotations

import pytest

from app.agent.resolve.payment import detect_payment
from app.messages.templates import LANGS, T

NO_CASH = [
    "I don't have cash right now", "no cash at the moment", "sorry, out of cash", "I have no money",  # en
    "cash nahi hai abhi", "paise nahi hain", "cash ready nahi hai", "paisa nhi hai abhi",  # hinglish
    "कैश नहीं है अभी", "पैसे नहीं हैं", "अभी पैसे नहीं है",  # hindi
    "பணம் இல்லை", "கையில் காசு இல்லை", "cash illai",  # tamil
    "డబ్బులు లేవు", "ಹಣ ಇಲ್ಲ",  # telugu, kannada (native_check)
]  # fmt: skip
PREPAID = [
    "I will pay online", "can I pay by UPI?", "send me the payment link", "prepaid is fine",  # en
    "UPI se pay kar dunga", "online payment kar dunga", "link bhej do", "cash nahi, UPI se dunga",  # hinglish
    "मैं यूपीआई से भुगतान करूँगा", "ऑनलाइन पेमेंट कर दूँगा", "पेमेंट लिंक भेज दीजिए",  # hindi
    "நான் ஆன்லைனில் செலுத்துகிறேன்", "யுபிஐ மூலம் கட்டுகிறேன்", "பணம் இல்லை, ஆன்லைன் பண்றேன்",  # tamil
    "ఆన్‌లైన్ లో చెల్లిస్తాను", "ಆನ್‌ಲೈನ್ ಪಾವತಿ ಮಾಡ್ತೀನಿ",  # telugu, kannada (native_check)
]  # fmt: skip
NOT_PAYMENT = [
    "kal subah bhej do", "tomorrow evening please", "mera address galat hai", "stop wasting my time",
    "ok", "haan", "yes", "what is the cricket score today?", "नमस்தே", "நாளை மாலை",
]  # fmt: skip


@pytest.mark.parametrize("text", NO_CASH)
def test_no_cash_is_recognised(text: str) -> None:
    assert detect_payment(text)[0] == "no_cash"


@pytest.mark.parametrize("text", PREPAID)
def test_paying_online_is_recognised_and_beats_no_cash(text: str) -> None:
    assert detect_payment(text)[0] == "prepaid"


@pytest.mark.parametrize("text", NOT_PAYMENT)
def test_other_talk_is_not_payment(text: str) -> None:
    assert detect_payment(text)[0] == "none"


@pytest.mark.parametrize("text", ["UPI nahi chalta mere paas", "no UPI, only cash", "online nahi karunga"])
def test_ruling_the_online_way_out_is_not_a_request_to_go_prepaid(text: str) -> None:
    assert detect_payment(text)[0] != "prepaid"


PAY_KEYS = ("open_cod", "offer_prepaid", "propose_prepaid", "pay_done_ask_when", "pay_done_booked")


@pytest.mark.parametrize("key", PAY_KEYS)
@pytest.mark.parametrize("lang", LANGS)
def test_no_prepaid_sentence_asks_for_a_upi_id_or_says_a_payment_arrived(key: str, lang: str) -> None:
    text = T[key][lang].lower()
    for banned in (
        "upi id",
        "upi आईडी",
        "यूपीआई आईडी",
        "யுபிஐ ஐடி",
        "vpa",
        "otp",
        "received",
        "mil gaya",
        "मिल गया",
        "பெறப்பட்டது",
    ):
        assert banned not in text, (key, lang, banned)
    assert "link" in text or "लिंक" in text or "லிங்க்" in text
