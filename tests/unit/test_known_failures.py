"""What slips through without an Indic NER model.

Each case is a real gap, written as a test that is expected to fail (strict xfail). The day a
model is plugged in and one of these starts passing, the suite fails loudly so the marker
gets removed. Count them with:  uv run pytest tests/unit/test_known_failures.py -rx

Synthetic data only. Names are made up.
"""

from __future__ import annotations

import pytest

from app.privacy.masker import mask

CUSTOMER = "Kavya Sharma"

# (id, text, the value that should not survive)
NO_CUE_NAMES = [
    ("hinglish-subject", "Priya ne order kiya tha", "Priya"),
    ("hinglish-bhai", "Rajesh bhai ko call karo", "Rajesh"),
    ("en-deliver-to", "Deliver to Suresh Kumar please", "Suresh"),
    ("en-title", "Mr Iyer will receive it", "Iyer"),
    ("en-weak-cue-lowercase", "i am suresh", "suresh"),
    ("hi-subject", "प्रिया ने ऑर्डर किया था", "प्रिया"),
    ("ta-subject", "பிரியா ஆர்டர் செய்தார்", "பிரியா"),
    ("te-subject", "ప్రియ ఆర్డర్ చేసింది", "ప్రియ"),
    ("kn-subject", "ಪ್ರಿಯಾ ಆರ್ಡರ್ ಮಾಡಿದ್ದಾರೆ", "ಪ್ರಿಯಾ"),
]

# Places typed with no cue word. The masker cannot know a locality or city from any other word,
# which is why the address phase sends the model no customer text at all (test_model_gate.py).
UNCUED_PLACES = [
    ("locality-koramangala", "Deliver at Koramangala", "Koramangala"),
    ("locality-whitefield", "Whitefield mein hai ghar", "Whitefield"),
    ("locality-bandra", "Bandra West, Mumbai", "Bandra"),
    ("locality-banjara", "Banjara Hills Hyderabad", "Banjara"),
    ("locality-adyar", "Adyar, Chennai", "Adyar"),
    ("locality-hindi", "कोरमंगला में रहता हूँ", "कोरमंगला"),
    ("locality-tamil", "அடையாறு", "அடையாறு"),
    ("city-bengaluru", "Bengaluru", "Bengaluru"),
    ("city-mumbai-in-sentence", "I live in Mumbai", "Mumbai"),
    ("city-unlisted", "Ranchi", "Ranchi"),
    ("city-hindi", "मैं दिल्ली में हूँ", "दिल्ली"),
    ("city-tamil", "சென்னையில் இருக்கிறேன்", "சென்னை"),
]

OTHER_GAPS = [
    # the order-record name written in another script: no transliteration yet
    ("customer-name-in-devanagari", "काव्या शर्मा का पार्सल", "काव्या"),
    ("customer-name-in-tamil", "காவ்யா ஷர்மா", "காவ்யா"),
    # digits spelled out as words
    ("digits-as-english-words", "nine eight seven six five four three two one zero", "nine eight"),
    ("digits-as-hindi-words", "नौ आठ सात छह पाँच चार तीन दो एक शून्य", "नौ आठ"),
]


@pytest.mark.xfail(reason="no cue and no NER model", strict=True)
@pytest.mark.parametrize(("_id", "text", "secret"), NO_CUE_NAMES, ids=[c[0] for c in NO_CUE_NAMES])
def test_name_without_a_cue_slips_through(_id: str, text: str, secret: str) -> None:
    assert secret not in str(mask(text, CUSTOMER))


@pytest.mark.xfail(reason="not handled without transliteration or word-digit parsing", strict=True)
@pytest.mark.parametrize(("_id", "text", "secret"), OTHER_GAPS, ids=[c[0] for c in OTHER_GAPS])
def test_other_known_gaps(_id: str, text: str, secret: str) -> None:
    assert secret not in str(mask(text, CUSTOMER))


@pytest.mark.xfail(reason="no cue word and no NER or place list: masking cannot see it", strict=True)
@pytest.mark.parametrize(("_id", "text", "secret"), UNCUED_PLACES, ids=[c[0] for c in UNCUED_PLACES])
def test_uncued_locality_or_city_slips_through(_id: str, text: str, secret: str) -> None:
    assert secret not in str(mask(text, CUSTOMER))
