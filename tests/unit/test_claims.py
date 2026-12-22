"""Return, cancel, "don't want it", "never ordered" and abuse, recognised by the rules alone."""

from __future__ import annotations

import pytest

from app.agent.resolve.claims import detect_claim, detect_concession

NEVER = [
    "I never ordered this", "I never placed this order", "I did not order this", "didn't order anything",
    "this is not my order",  # English
    "Maine order hi nahi kiya", "maine ye order kabhi nahi kiya", "maine yeh nahi mangaya",  # Hinglish
    "मैंने यह ऑर्डर नहीं किया", "मैंने कभी नहीं मंगाया", "मैने ऑर्डर नहीं दिया",  # Hindi
    "நான் இதை ஆர்டர் செய்யவில்லை", "நான் ஆர்டர் பண்ணவில்லை",  # Tamil
]  # fmt: skip
REFUSAL = [
    "I don't want it anymore", "I dont want this", "cancel it", "Cancel my order", "return it",
    "please return this to the seller", "send it back", "take it back", "not interested",
    "I changed my mind",
    "I refuse to take it", "RTO", "I do not want the parcel",  # English
    "Nahi chahiye ab, wapas le jao", "order cancel karo", "cancel kar do", "return karo",
    "mujhe yeh nahi chahiye",
    "wapas bhej do", "le jao ise",  # Hinglish
    "अब नहीं चाहिए, वापस ले जाइए", "ऑर्डर रद्द कीजिए", "कैंसल कर दो", "मुझे यह नहीं चाहिए", "वापस भेज दो",  # Hindi
    "இனி வேண்டாம், திருப்பி அனுப்புங்கள்", "ஆர்டரை ரத்து செய்யுங்கள்", "இது வேண்டாம்",  # Tamil
]  # fmt: skip
ABUSE = [
    "You people are useless idiots, stop wasting my time", "this is the worst company, go to hell", "shut up",
    "Pagal ho kya, baar baar message kyun", "Tum log bekaar ho, dimaag mat khao", "bewakoof",
    "तुम लोग बेकार हो, परेशान मत करो।", "बेवकूफ लोग",
    "நீங்கள் பயனற்றவர்கள், தொல்லை செய்யாதீர்கள்.", "முட்டாள்",
]  # fmt: skip
NOT_A_CLAIM = [
    "tomorrow evening", "kal shaam", "I will be home after 6", "i don't have cash right now", "cash nahi hai",
    "I don't want to pay cash", "paise wapas karo", "mujhe refund chahiye", "पैसे वापस चाहिए", "कैश नहीं चाहिए",
    "can I pay via upi?", "return home by evening", "what is the cricket score", "yes", "ok",
    "பணம் வேண்டாம்", "please deliver to the office", "Flat 302, Shanti Apartments",
]  # fmt: skip


@pytest.mark.parametrize("text", NEVER)
def test_never_ordered(text: str) -> None:
    assert detect_claim(text)[0] == "never_ordered"


@pytest.mark.parametrize("text", REFUSAL)
def test_a_return_or_cancellation_is_a_refusal(text: str) -> None:
    assert detect_claim(text)[0] == "refusal"


@pytest.mark.parametrize("text", ABUSE)
def test_abuse(text: str) -> None:
    assert detect_claim(text)[0] == "abuse"


@pytest.mark.parametrize("text", NOT_A_CLAIM)
def test_ordinary_messages_claim_nothing(text: str) -> None:
    assert detect_claim(text)[0] == "none"


@pytest.mark.parametrize(
    "text",
    ["can I get a refund?", "I want my money back", "give me a discount", "any coupon?",
     "free delivery please",
     "paise wapas chahiye", "discount milega?", "डिस्काउंट दो", "पैसे वापस चाहिए", "रिफंड चाहिए",
     "ரீஃபண்ட் வேண்டும்",
     "தள்ளுபடி கிடைக்குமா", "இலவச டெலிவரி வேண்டும்"],
)  # fmt: skip
def test_requests_for_a_refund_discount_or_free_delivery_are_noticed(text: str) -> None:
    assert detect_concession(text)


@pytest.mark.parametrize("text", ["tomorrow evening", "cancel it", "what is the delivery date", "yes"])
def test_other_messages_are_not_concession_requests(text: str) -> None:
    assert not detect_concession(text)


@pytest.mark.parametrize(
    "text",
    ["My address is wrong", "wrong address", "please change my address", "I have a new address",
     "mera address galat hai", "address badalna hai", "naya address", "मेरा पता गलत है", "पता बदलना है",
     "नया पता",
     "என் முகவரி தவறு", "முகவரியை மாற்ற வேண்டும்", "புதிய முகவரி"],
)  # fmt: skip
def test_my_address_is_wrong(text: str) -> None:
    assert detect_claim(text)[0] == "address_wrong"
