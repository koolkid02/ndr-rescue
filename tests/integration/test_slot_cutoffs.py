"""Slot cutoffs and clock times, end to end, with a fixed clock. Monday 21 Dec 2026 unless said otherwise.

We deliver in slots, never at exact times: a clock time only picks a slot and is never repeated back.
"""

from __future__ import annotations

import pytest

from tests.conftest import MON
from tests.integration.helpers import AWB, Env, ist

TUE = "Tue 22 Dec"
FROM_TOMORROW = {"en": "from tomorrow", "hinglish": "kal se", "hi": "कल से", "ta": "நாளை முதல்"}
FROM_TODAY = {"en": "from today", "hinglish": "aaj se", "hi": "आज से", "ta": "இன்று முதல்"}


def _env(lang: str, h: int, m: int = 0, reason: str = "CUSTOMER_NOT_REACHABLE") -> Env:
    env = Env(lang=lang, reason=reason)
    env.at = ist(MON, h, m)
    return env


@pytest.mark.parametrize("lang", ["en", "hinglish", "hi", "ta"])
def test_the_opening_says_from_tomorrow_when_no_slot_is_left_today(lang: str) -> None:
    opening = _env(lang, 21).start()["messages"][0]["text"]
    assert FROM_TOMORROW[lang] in opening and FROM_TODAY[lang] not in opening


@pytest.mark.parametrize("lang", ["en", "hinglish", "hi", "ta"])
def test_the_opening_says_from_today_while_a_slot_is_left(lang: str) -> None:
    opening = _env(lang, 7).start()["messages"][0]["text"]
    assert FROM_TODAY[lang] in opening and FROM_TOMORROW[lang] not in opening


def test_a_sunday_never_offers_today() -> None:
    env = Env(lang="en")
    env.today[0] = env.today[0].replace(day=27)
    env.at = ist(env.today[0], 6)
    assert "from tomorrow" in env.start()["messages"][0]["text"]


@pytest.mark.parametrize(
    ("lang", "text"),
    [("en", "today morning"), ("hinglish", "aaj subah"), ("hi", "आज सुबह"), ("ta", "இன்று காலை")],
)
def test_today_morning_at_9_pm_is_refused_with_from_tomorrow_and_nothing_is_written(
    lang: str, text: str
) -> None:
    env = _env(lang, 21)
    cid = env.start()["conversation_id"]
    reply = env.say(cid, text)[0]
    assert FROM_TOMORROW[lang] in reply
    assert env.fake.posts("reattempt") == [] and env.fake.applied(AWB) == 0


def test_a_passed_slot_names_what_is_still_open_today() -> None:
    env = _env("en", 9)  # morning is gone (08:00), afternoon and evening remain
    cid = env.start()["conversation_id"]
    reply = env.say(cid, "today morning")[0]
    assert "afternoon, evening" in reply and "morning," not in reply
    assert "Shall I book" not in reply and env.fake.posts("reattempt") == []
    assert "Shall I book" in env.say(cid, "today afternoon")[0]  # carries on with today


@pytest.mark.parametrize("lang", ["hinglish", "hi", "ta"])
def test_a_passed_slot_is_explained_in_the_customers_language(lang: str) -> None:
    text = {"hinglish": "aaj subah", "hi": "आज सुबह", "ta": "இன்று காலை"}[lang]
    env = _env(lang, 9)
    cid = env.start()["conversation_id"]
    reply = env.say(cid, text)[0]
    assert "Shall I book" not in reply and "{" not in reply and env.fake.posts("reattempt") == []


def test_the_cutoff_is_rechecked_just_before_the_write() -> None:
    env = _env("en", 14, 50)
    cid = env.start()["conversation_id"]
    assert "Shall I book" in env.say(cid, "today evening")[0]
    env.at = ist(MON, 15, 5)  # the customer takes their time: the evening slot closed meanwhile
    reply = env.say(cid, "yes")[0]
    assert "from tomorrow" in reply
    assert env.fake.posts("reattempt") == [] and env.fake.applied(AWB) == 0


def test_a_slot_just_before_its_cutoff_still_books() -> None:
    env = _env("en", 14, 59)
    cid = env.start()["conversation_id"]
    env.say(cid, "today evening")
    assert "booked" in env.say(cid, "yes")[0].lower()
    assert env.fake.applied(AWB) == 1


# ---------------------------------------------------------------------------- clock times


@pytest.mark.parametrize(
    ("lang", "text", "slot_word"),
    [
        ("en", "tomorrow at 5 pm", "evening"),
        ("hinglish", "kal 5 baje", "shaam"),
        ("hi", "कल 5 बजे", "शाम"),
        ("ta", "நாளை 5 மணி", "மாலை"),
    ],
)
def test_a_clear_clock_time_maps_to_a_slot_and_is_confirmed_without_repeating_the_time(
    lang: str, text: str, slot_word: str
) -> None:
    env = _env(lang, 9)
    cid = env.start()["conversation_id"]
    reply = env.say(cid, text)[0]
    assert slot_word in reply and TUE in reply
    assert "5 pm" not in reply and "5 baje" not in reply and "5:00" not in reply
    assert env.fake.posts("reattempt") == []  # confirmed first
    env.say(cid, "yes" if lang == "en" else "haan" if lang == "hinglish" else "हाँ" if lang == "hi" else "ஆம்")
    assert env.fake.next_attempt(AWB) == ("2026-12-22", "evening")


@pytest.mark.parametrize(
    ("text", "slot"),
    [("tomorrow 7 am", "morning"), ("tomorrow 12 pm", "afternoon"), ("tomorrow 3 pm", "afternoon"),
     ("tomorrow 17:30", "evening"), ("tomorrow 8:59 pm", "evening"), ("tomorrow 06:00", "morning")],
)  # fmt: skip
def test_time_boundaries(text: str, slot: str) -> None:
    env = _env("en", 9)
    cid = env.start()["conversation_id"]
    assert slot in env.say(cid, text)[0]


@pytest.mark.parametrize(
    ("lang", "text", "night_word"),
    [
        ("en", "tomorrow 12 am", "night"),
        ("hinglish", "kal 12 am", "raat"),
        ("hi", "कल 12 am", "रात"),
        ("ta", "நாளை 12 am", "இரவி"),
        ("en", "tomorrow 9 pm", "night"),
        ("en", "tomorrow night", "night"),
        ("hinglish", "kal raat 8 baje", "raat"),
    ],
)
def test_night_times_get_no_delivery_and_the_three_slots(lang: str, text: str, night_word: str) -> None:
    env = _env(lang, 9)
    cid = env.start()["conversation_id"]
    reply = env.say(cid, text)[0]
    assert night_word in reply and "Shall I book" not in reply
    assert env.fake.posts("reattempt") == []
    # the day they gave is kept: naming a slot now completes the booking
    assert TUE in env.say(cid, {"en": "evening", "hinglish": "shaam", "hi": "शाम", "ta": "மாலை"}[lang])[0]


@pytest.mark.parametrize(
    ("lang", "text"),
    [("en", "tomorrow at 10"), ("hinglish", "kal 10 baje"), ("hi", "कल 10 बजे"), ("ta", "நாளை 10 மணி"),
     ("en", "tomorrow 5-7 pm"), ("en", "tomorrow morning 5 pm"), ("en", "tomorrow 9 or 10")],
)  # fmt: skip
def test_an_unclear_time_is_asked_about_never_guessed(lang: str, text: str) -> None:
    env = _env(lang, 9)
    cid = env.start()["conversation_id"]
    reply = env.say(cid, text)[0]
    assert "Shall I book" not in reply and "{" not in reply
    assert env.fake.posts("reattempt") == []


def test_a_slot_word_settles_an_unclear_hour() -> None:
    env = _env("en", 9)
    cid = env.start()["conversation_id"]
    assert "morning" in env.say(cid, "tomorrow morning 10")[0]
