"""30 fresh phrasings for the chat-ux work, written after the rules, not used to build them.

Each is checked against the local rules only (no model): is the question named, is the dispute seen, is the day
and slot read through the spelling slips. Run:  uv run python -m evals.ux_phrasings
A miss is a lesson about a cause (a missing form of a question), not a phrase to add.
"""

# ruff: noqa: E501
from __future__ import annotations

import sys
from datetime import date

from app.agent.resolve.resolver import resolve

TODAY = date(2026, 12, 21)  # a Monday
# (language, text, what the rules should find)
#   ("info", name)  ("dispute",)  ("when", ISO date, slot)
PHRASINGS: list[tuple[str, str, tuple[str, ...]]] = [
    ("en", "Can you tell me the address you were trying to deliver to?", ("info", "address")),
    ("en", "What time was the attempt made?", ("info", "when_came")),
    ("en", "so why wasn't it delivered?", ("info", "why_failed")),
    ("en", "who said they didn't want it?", ("info", "who_refused")),
    ("en", "remind me what was in this order", ("info", "what_ordered")),
    ("en", "what's the total I need to pay on delivery?", ("info", "how_much")),
    ("en", "where's my package right now?", ("info", "where_is")),
    ("en", "by when can I expect it?", ("info", "when_arrive")),
    ("en", "which delivery company is this?", ("info", "courier")),
    ("en", "can I have the delivery guy's contact?", ("info", "driver")),
    ("hinglish", "aap log kis address pe gaye the?", ("info", "address")),
    ("hinglish", "kitne baje aaye the aap log?", ("info", "when_came")),
    ("hinglish", "delivery nahi hui, kya problem thi?", ("info", "why_failed")),
    ("hinglish", "mujhe kitna pay karna padega?", ("info", "how_much")),
    ("hinglish", "mera saman abhi kahan pahuncha hai?", ("info", "where_is")),
    ("hinglish", "kab tak mil jayega mujhe?", ("info", "when_arrive")),
    ("hi", "आपने कौन से पते पर कोशिश की थी?", ("info", "address")),
    ("hi", "मेरे ऑर्डर में क्या सामान था?", ("info", "what_ordered")),
    ("hi", "यह किस कूरियर कंपनी से है?", ("info", "courier")),
    ("ta", "நான் எவ்வளவு பணம் கட்ட வேண்டும்?", ("info", "how_much")),
    ("ta", "என் பொருள் இப்போது எங்கே இருக்கிறது?", ("info", "where_is")),
    ("ta", "அது எப்போது கைக்கு வரும்?", ("info", "when_arrive")),
    ("en", "I was sitting at home the entire day, no one rang the bell", ("dispute",)),
    ("hinglish", "main toh ghar par hi tha, koi aaya nahi", ("dispute",)),
    ("hi", "मैं पूरे दिन घर पर था, कोई नहीं आया", ("dispute",)),
    ("ta", "நான் வீட்டிலேயே இருந்தேன், யாரும் வரவில்லை", ("dispute",)),
    ("hinglish", "kal evng bhej do", ("when", "2026-12-22", "evening")),
    ("en", "tomrrow afternoom pls", ("when", "2026-12-22", "afternoon")),
    ("en", "wednesdy evenning works", ("when", "2026-12-23", "evening")),
    ("hinglish", "aaj saam ko aa jao", ("when", "2026-12-21", "evening")),
]


def check(text: str, expect: tuple[str, ...]) -> bool:
    f = resolve(text, TODAY).safe
    if expect[0] == "info":
        return f.info_q == expect[1]
    if expect[0] == "dispute":
        return f.dispute
    return not isinstance(f.date, str) and f.date.isoformat() == expect[1] and f.slot == expect[2]


def main() -> None:
    misses = [(lang, text, exp) for lang, text, exp in PHRASINGS if not check(text, exp)]
    n = len(PHRASINGS)
    print(f"{n - len(misses)}/{n} = {100 * (n - len(misses)) / n:.1f}%")
    by: dict[str, list[int]] = {}
    for lang, text, exp in PHRASINGS:
        by.setdefault(lang, [0, 0])[1] += 1
        by[lang][0] += check(text, exp)
    print({k: f"{a}/{b}" for k, (a, b) in by.items()})
    for lang, text, exp in misses:
        f = resolve(text, TODAY).safe
        print(
            "MISS",
            lang,
            exp,
            "| got info_q=",
            f.info_q,
            "dispute=",
            f.dispute,
            "date=",
            f.date,
            "slot=",
            f.slot,
        )
    sys.exit(0)


if __name__ == "__main__":
    main()
