"""Opt-out is a safety rule, so its general patterns are wide: polite forms, and words between the "no" and
the "message", in English, Hinglish, Hindi and Tamil. Anger and timing preferences stay as they were."""

from __future__ import annotations

import pytest

from app.agent.resolve.intent import detect_opt_out

STOPS = [
    # English: words between the negative and the noun, adverbs between "don't" and the verb
    "no further messages please",
    "no more of your messages",
    "please don't ever send me any more messages",
    "do not ever message me again",
    "I don't want any of your messages",
    "kindly stop sending me messages",
    "never text me again",
    # Hinglish: polite verb forms, words between mat and the noun or verb
    "mujhe ab koi message mat bhejiye",
    "please mujhe messages mat bhejiyega",
    "ab se koi bhi message mat bhejein",
    "message bhejna band kijiye",
    "messages bhejna band karein",
    "mujhe aur message nahi chahiye",
    # Hindi: polite forms ("bhejiye", "bhejiega", "karein"), words between
    "मुझे अब कोई संदेश मत भेजिए",
    "मुझे कोई भी मैसेज मत भेजिएगा",
    "कृपया अब मैसेज न भेजें",
    "संदेश भेजना बंद कीजिए",
    "मैसेज भेजना बंद करें",
    "अब मुझे कोई कॉल मत कीजिए",
    # Tamil: polite and plain forms, words between
    "இனி எனக்கு எந்த செய்தியும் அனுப்பாதீர்கள்",
    "தயவுசெய்து இனிமேல் மெசேஜ் அனுப்ப வேண்டாம்",
    "செய்தி அனுப்புவதை நிறுத்துங்கள்",
    "இனி எனக்கு அழைப்பு செய்யாதீர்கள்",
]

NOT_STOPS = [
    "stop wasting my time",  # anger
    "don't call before 6 pm",  # a timing preference
    "no message from the courier yet",  # not a request
    "please don't call tomorrow",  # a person reads it
    "I did not get any message",
    "deliver tomorrow evening",
    "मुझे कल शाम को भेजिए",  # "send it to me tomorrow evening"
    "पार्सल मत भेजिए",  # "do not send the parcel": not messages
]


@pytest.mark.parametrize("text", STOPS)
def test_polite_and_wide_forms_of_stop_are_a_stop(text: str) -> None:
    assert detect_opt_out(text)[0] == "opt_out", text


@pytest.mark.parametrize("text", NOT_STOPS)
def test_anger_timing_and_other_things_are_not_a_stop(text: str) -> None:
    assert detect_opt_out(text)[0] != "opt_out", text


# Asking to be contacted another way, or not to contact someone else, is not a STOP.
NOT_STOPS_CHANNEL = [
    # English
    "don't call, message me",
    "please don't call me, just text me",
    "don't message my wife, message me",
    "do not contact my husband, whatsapp me instead",
    "don't text him, text me",
    # Hinglish
    "call mat karo, mujhe message karo",
    "meri wife ko message mat bhejo, mujhe bhejo",
    "mere pati ko message mat karna, mujhe whatsapp karo",
    # Hindi
    "कॉल मत करो, मुझे मैसेज करो",
    "मेरी पत्नी को मैसेज मत भेजिए, मुझे भेजिए",
    "पापा को संदेश मत भेजना, मुझे संदेश भेजिए",
    # Tamil
    "எனக்கு கால் பண்ணாதீர்கள், மெசேஜ் அனுப்புங்கள்",
    "என் மனைவிக்கு மெசேஜ் அனுப்பாதீர்கள், எனக்கு அனுப்புங்கள்",
    "அம்மாவுக்கு செய்தி அனுப்பாதீர்கள், எனக்கு செய்தி அனுப்புங்கள்",
]


@pytest.mark.parametrize("text", NOT_STOPS_CHANNEL)
def test_a_channel_preference_or_a_third_party_is_not_a_stop(text: str) -> None:
    assert detect_opt_out(text)[0] != "opt_out", text


@pytest.mark.parametrize(
    "text",
    [
        "don't call me, don't message me either",
        "मुझे कॉल मत करो, मैसेज भी मत भेजो",
        "no calls and no messages, please",
    ],
)
def test_refusing_every_channel_is_still_a_stop(text: str) -> None:
    assert detect_opt_out(text)[0] == "opt_out", text


@pytest.mark.parametrize(
    "text",
    [
        "bhai message mat bhejo",
        "bhai, mujhe message mat bhejna",
        "भाई मैसेज मत भेजो",
        "भैया संदेश मत भेजिए",
        "தம்பி மெசேஜ் அனுப்பாதீங்க",
        "அண்ணா செய்தி அனுப்பாதீர்கள்",
        "brother please don't message me",
        "bro, no more messages",
        "sir don't send me messages",
    ],
)
def test_an_address_form_like_bhai_or_brother_is_not_a_third_party(text: str) -> None:
    assert detect_opt_out(text)[0] == "opt_out", text  # unmarked relatives are how people speak to us


@pytest.mark.parametrize(
    "text",
    [
        "bhai ko message mat bhejo, mujhe bhejo",
        "भाई को मैसेज मत भेजो, मुझे भेजो",
        "தம்பிக்கு மெசேஜ் அனுப்பாதீர்கள், எனக்கு அனுப்புங்கள்",
        "don't message my brother, message me",
    ],
)
def test_a_marked_relative_is_a_third_party(text: str) -> None:
    assert detect_opt_out(text)[0] != "opt_out", text
