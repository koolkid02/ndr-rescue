"""Payment talk: "no cash" and "I will pay online". Local rules, no model; the customer's words never leave.

The verdict only starts the prepaid flow. Nothing is written until the customer confirms, and we never ask
for a UPI ID. Hindi, Tamil, Telugu and Kannada cue words need a native speaker's check.
"""

from __future__ import annotations

from typing import Literal

import regex

from app.privacy.scripts import normalize

Payment = Literal["none", "no_cash", "prepaid"]

_CLAUSE = regex.compile(r"[,.;!?।\n]+")
_PREPAID = regex.compile(
    r"(?<![\w])(?:upi|gpay|google\s?pay|phone\s?pe|phonepe|paytm|bhim|prepaid|pre[\s\-]paid"
    r"|(?:pay|payment|paying|bhugtan|transfer)\s+(?:online|link)|online\s+(?:pay\w*|payment|transfer|de|kar)"
    r"|net\s?banking|card\s+(?:se|se\s+pay|payment)|payment\s+link|link\s+(?:bhej\w*|send|do|de)"
    r")(?![\w])"
    r"|यूपीआई|ऑनलाइन|प्रीपेड|पेमेंट\s+लिंक|लिंक\s+भेज"  # no word boundary: vowel signs are not \w
    r"|யுபிஐ|ஆன்லைன|பிரீபெய்டு|ప్రీపెయిడ్|ఆన్[\s\u200c\u200d]?లైన్|యూపీఐ"
    r"|ಆನ್[\s\u200c\u200d]?ಲೈನ್|ಪ್ರೀಪೇಡ್|ಯುಪಿಐ",
    regex.I,
)
_BARE_ONLINE = regex.compile(
    r"^\s*(?:ok\s+|haan\s+|yes\s+)?online(?:\s+(?:please|pls|hi|karo|kar\s?do|chalega))?\s*$", regex.I
)  # "online" alone answers our question; inside a sentence ("I ordered online") it says nothing
_NO_CASH = regex.compile(
    r"(?<![\w])(?:no\s+cash|(?:do\s*not|don'?t|dont)\s+have\s+(?:any\s+)?(?:cash|money)|no\s+money"
    r"|out\s+of\s+cash|short\s+(?:of|on)\s+cash|without\s+cash|cash\s+(?:is\s+)?not\s+(?:available|ready)"
    r"|(?:cash|paise|paisa|paisay|nakad|rokad)\s+(?:abhi\s+|ready\s+|available\s+)?(?:nahi|nahin|nhi|nai|nahi\s+hai)"
    r"|(?:cash|paise|paisa)\s+(?:kam|khatam)"
    r"|(?:कैश|पैसे|पैसा|नकद|रुपये)\s*(?:अभी\s+)?(?:नहीं|नही|नहि|कम|खत्म)"
    r"|(?:பணம்|காசு|கேஷ்|கேஸ்|ரொக்கம்|cash)\s*(?:இல்லை|இல்ல|இல்லீங்க|illai|illa)"
    r"|డబ్బ\w*\s*(?:లేవు|లేదు)|ಹಣ\s*(?:ಇಲ್ಲ|ಇಲ್ಲವಲ್ಲ)|ಕ್ಯಾಶ್\s*ಇಲ್ಲ)(?![\w])",
    regex.I,
)
_NEGATED_ONLINE = regex.compile(
    r"(?<![\w])(?:upi|online|prepaid|card|ऑनलाइन|यूपीआई|ஆன்லைன்|யுபிஐ)\s+(?:se\s+)?(?:nahi|nahin|nhi|नहीं|நாட்?\s*இல்லை|இல்லை)"
    r"|(?:no|not|don'?t\s+(?:want|have))\s+(?:upi|online|prepaid|card)(?![\w])",
    regex.I,
)


def detect_payment(text: str) -> tuple[Payment, str]:
    """Verdict and rule id. An online-payment word beats "no cash" ("cash nahi hai, UPI se de dunga"),
    unless the customer rules the online way out ("UPI nahi chalta")."""
    flat = normalize(text)
    prepaid = no_cash = False
    for clause in _CLAUSE.split(flat):
        if _NEGATED_ONLINE.search(clause):
            no_cash = True  # "no UPI" is not a request to go prepaid
            continue
        prepaid = prepaid or bool(_PREPAID.search(clause) or _BARE_ONLINE.match(clause))
        no_cash = no_cash or bool(_NO_CASH.search(clause))
    if prepaid:
        return "prepaid", "PAY-PREPAID-01"
    if no_cash:
        return "no_cash", "PAY-NOCASH-01"
    return "none", "PAY-NONE-01"
