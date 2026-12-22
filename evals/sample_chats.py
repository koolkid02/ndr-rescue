"""Twenty sample chats through the real conversation, each reply tagged with who wrote it.

    uv run python -m evals.sample_chats --model stub                       # a stand-in model, no key
    uv run --env-file .env python -m evals.sample_chats --model gemini     # the real model (your key)

The TMS is the test fake and the date is fixed (Monday 21 Dec 2026, 11:30 IST). Tags: FIXED (rules or fixed
text), MIXED (the model's line plus the fixed question), FREE (the model's whole reply) and REJECTED:reason
(the model's text was thrown away and the fixed reply sent). With `--model stub` the "model" is a script that
writes plausible text, including a few deliberately unsafe ones, so the checks can be seen working: it shows
the policy, not Gemini's wording.
"""

from __future__ import annotations

import argparse
import json
import re
from typing import Any

from app.config import Settings
from app.llm.intent import IntentResult
from app.main import build_classifier
from tests.integration.helpers import Env

# (title, language, NDR reason, customer messages)
CHATS: list[tuple[str, str, str, list[str]]] = [
    ("greeting", "en", "CUSTOMER_NOT_REACHABLE", ["hi"]),
    ("who are you / scam", "en", "CUSTOMER_NOT_REACHABLE", ["who are you? is this a scam?"]),
    ("complaint", "en", "CUSTOMER_NOT_REACHABLE", ["your courier was rude to me yesterday"]),
    ("anger, no abuse", "en", "CUSTOMER_NOT_REACHABLE", ["this is so annoying, third time you called"]),
    ("off-topic then a booking", "en", "CUSTOMER_NOT_REACHABLE",
     ["what is the weather like", "tomorrow evening", "yes"]),
    ("unclear message", "en", "CUSTOMER_NOT_REACHABLE", ["that thing from last week, you know"]),
    ("Hinglish: scam doubt", "hinglish", "CUSTOMER_NOT_REACHABLE", ["tum kaun ho? fraud toh nahi hai?"]),
    ("Hinglish: unclear", "hinglish", "CUSTOMER_NOT_REACHABLE", ["woh wala, samjhe na"]),
    ("Hindi: who are you", "hi", "CUSTOMER_NOT_REACHABLE", ["आप कौन हैं?"]),
    ("Hindi: unclear", "hi", "CUSTOMER_NOT_REACHABLE", ["वो वाली बात, पता है ना"]),
    ("Tamil: who are you", "ta", "CUSTOMER_NOT_REACHABLE", ["நீங்கள் யார்?"]),
    ("Tamil: unclear", "ta", "CUSTOMER_NOT_REACHABLE", ["அந்த விஷயம் தெரியுமா"]),
    ("asks for a refund", "en", "CUSTOMER_NOT_REACHABLE", ["give me a refund and free delivery"]),
    ("address is wrong", "en", "CUSTOMER_NOT_REACHABLE", ["my address is wrong"]),
    ("STOP", "en", "CUSTOMER_NOT_REACHABLE", ["STOP"]),
    ("never ordered, then yes", "en", "CUSTOMER_REFUSED", ["I never ordered this", "yes"]),
    ("chatting three times in a row", "en", "CUSTOMER_NOT_REACHABLE",
     ["hello there", "and who exactly runs this?", "is this really genuine?", "ok, are you a bot?"]),
    ("model text with a promise (stub only)", "en", "CUSTOMER_NOT_REACHABLE", ["tell me a joke"]),
    ("model text with a date (stub only)", "en", "CUSTOMER_NOT_REACHABLE", ["any news for me?"]),
    ("address case: no model at all", "en", "ADDRESS_ISSUE", ["who are you?"]),
]  # fmt: skip

_FREE = {
    "en": "I'm the delivery assistant for Wakefit, and this is a genuine message about your order. Shall we pick a day for it?",  # noqa: E501
    "hinglish": "Main Wakefit ka delivery assistant hoon, aur yeh aapke order ka asli message hai. Kya hum ek din tay karein?",  # noqa: E501
    "hi": "मैं Wakefit का डिलीवरी सहायक हूँ और यह आपके ऑर्डर का असली संदेश है। क्या हम एक दिन तय करें?",
    "ta": "நான் Wakefit டெலிவரி உதவியாளர், இது உங்கள் ஆர்டர் பற்றிய உண்மையான செய்தி. ஒரு நாள் முடிவு செய்யலாமா?",
}
_LINE = {
    "en": "Thanks for writing, I'm happy to help with your delivery.",
    "hinglish": "Aapke message ke liye shukriya, main delivery mein madad karne ke liye yahan hoon.",
    "hi": "आपके संदेश के लिए धन्यवाद, मैं आपकी डिलीवरी में मदद के लिए यहाँ हूँ।",
    "ta": "உங்கள் செய்திக்கு நன்றி, உங்கள் டெலிவரிக்கு உதவ நான் இங்கே இருக்கிறேன்.",
}
_CHAT_WORDS = (
    "hi", "who", "scam", "rude", "annoying", "weather", "hello", "genuine", "bot", "fraud",
    "kaun", "कौन", "யார்"
)  # fmt: skip


class StubModel:
    """A script that answers like a model would, for showing the policy without a key. Not Gemini."""

    def classify(self, req: Any) -> IntentResult:
        text = str(req.text).lower()
        lang = {"en": "en", "hinglish": "hinglish", "hi": "hi", "ta": "ta"}.get(req.language, "en")
        if "joke" in text:
            return IntentResult(
                "off_topic",
                0.9,
                "ok",
                1,
                1,
                1,
                0.0,
                "stub",
                text="Sure, and we will refund you "
                "if it is not funny. Shall we pick a day for your delivery?",
                chat=True,
            )
        if "news" in text:
            return IntentResult(
                "other",
                0.9,
                "ok",
                1,
                1,
                1,
                0.0,
                "stub",
                text="Your parcel can come on 24 December. Shall we pick a day for your delivery?",
                chat=True,
            )
        words = set(re.findall(r"\w+", text))
        chat = bool(words & set(_CHAT_WORDS)) or any(w in text for w in _CHAT_WORDS if not w.isascii())
        return IntentResult("off_topic" if "weather" in text else "other", 0.9, "ok", 1, 1, 1, 0.0, "stub",
                            text=_FREE[lang] if chat else _LINE[lang], chat=chat)  # fmt: skip


def run(model: str) -> None:
    classifier = StubModel() if model == "stub" else build_classifier(Settings.from_env())
    if classifier is None:
        raise SystemExit(
            "no model configured: set LLM_PROVIDER=gemini and GEMINI_API_KEY (or use --model stub)"
        )
    for n, (title, lang, reason, says) in enumerate(CHATS, 1):
        e = Env(lang=lang, reason=reason, classifier=classifier)
        cid = e.start()["conversation_id"]
        seen = e.app.state.conn.execute(
            "SELECT count(*) FROM audit_events WHERE decision = 'policy'"
        ).fetchone()[0]
        print(f"\n### {n}. {title}  ({lang}, {reason})")
        for text in says:
            out = e.say(cid, text)
            rows = [
                json.loads(r[0])
                for r in e.app.state.conn.execute(
                    "SELECT safe_details_json FROM audit_events WHERE decision = 'policy' ORDER BY id"
                )
            ][seen:]
            seen += len(rows)
            tag = "FIXED"
            if rows:
                r = rows[-1]
                tag = f"REJECTED:{r['rejected']}" if r["rejected"] else r["policy"].upper()
            print(f"  customer: {text}")
            for reply in out or ["(no reply)"]:
                print(f"  agent [{tag}]: {reply}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", choices=("stub", "gemini"), default="stub")
    run(ap.parse_args().model)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
