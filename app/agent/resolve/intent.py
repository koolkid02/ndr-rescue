"""Opt-out and confirmation: judged on intent, not on a single word.

"stop bhejna band karo" opts out; "stop wasting my time" is anger and does not. When the
intent is unclear the answer is "unknown", never a guess. Native-script words need a native
speaker's check.
"""

from __future__ import annotations

import regex

from app.agent.resolve.types import UNKNOWN, Confirmation, OptOut
from app.privacy.scripts import normalize

_CLAUSE = regex.compile(r"[,.;!?।\n]+")
_EXACT_STOP = frozenset({"stop", "stopp", "stopall", "unsubscribe", "optout"})

_GENERIC_STOP = regex.compile(
    r"(?<![\w])(?:stop|stopp|unsubscribe|opt[\s\-]?out"
    r"|(?:band|bandh|बंद)\s+(?:karo|kar\s?do|kardo|kro|kijiye|kijie|करो|कर\s?दो|कीजिए)"
    r"|रोको|रोकिए|நிறுத்த\w*|நிறுத்து\w*|ఆపండి|ఆపు\w*|ನಿಲ್ಲಿಸ\w*)(?![\w])",
    regex.I,
)
_MAT_PHRASE = regex.compile(
    r"(?<![\w])(?:mat|na|मत)\s+(?:bhejo|bhejna|bhejiye|karo|karna|भेजो|भेजना|करो|करना)(?![\w])", regex.I
)
_OBJ_NOUN = regex.compile(
    r"(?<![\w])(?:messages?|msgs?|sms|texts?|texting|whatsapp|calls?|calling|messaging|contact|notifications?"
    r"|संदेश|मैसेज|मेसेज|कॉल|செய்தி|மெசேஜ்|குறுஞ்செய்தி|அழைப்பு|கால்|మెసేజ్|సందేశ\w*|కాల్|ಸಂದೇಶ|ಮೆಸೇಜ್|ಕರೆ)",
    regex.I,
)
_OBJ_VERB = regex.compile(r"(?<![\w])(?:bhejna|bhejne|bhejana|bhejo|भेजना|भेजने|भेजो)(?![\w])", regex.I)
_DIRECT = regex.compile(
    r"(?<![\w])(?:(?:do\s*not|don'?t|dont|never)\s+(?:send|message|text|contact|call|whatsapp|bother|disturb)"
    r"|remove\s+(?:my\s+number|me\s+from))(?![\w])",
    regex.I,
)
_CONDITION = regex.compile(r"(?<![\w])(?:before|after|between|till|until|tak|se\s+pehle)(?![\w])", regex.I)
_ANGER_STOP = regex.compile(
    r"(?<![\w])stop\s+(?:wasting|being|acting|talking|lying|cheating|harassing|this|it)(?![\w])", regex.I
)
_NEGATED_STOP = regex.compile(
    r"(?<![\w])(?:don'?t|do\s+not|never|mat|nahi|nahin)\s+(?:\w+\s+)?(?:stop|band|रोको)(?![\w])", regex.I
)


def detect_opt_out(text: str) -> tuple[OptOut, str]:
    """Returns the verdict and the rule id that decided it."""
    flat = normalize(text)
    if "".join(ch for ch in flat.lower() if ch.isalpha()) in _EXACT_STOP:
        return "opt_out", "OPT-EXACT-01"
    verdict: OptOut = "none"
    rule = "OPT-NONE-01"
    for clause in _CLAUSE.split(flat):
        if not clause.strip():
            continue
        has_obj = bool(_OBJ_NOUN.search(clause) or _OBJ_VERB.search(clause))
        if _NEGATED_STOP.search(clause):
            verdict, rule = ("unknown", "OPT-NEG-01") if verdict == "none" else (verdict, rule)
        elif _GENERIC_STOP.search(clause) and has_obj:
            return "opt_out", "OPT-STOP-01"
        elif _MAT_PHRASE.search(clause) and _OBJ_NOUN.search(clause):
            return "opt_out", "OPT-MAT-01"
        elif _DIRECT.search(clause) and not _CONDITION.search(clause):
            return "opt_out", "OPT-DIRECT-01"
        elif _ANGER_STOP.search(clause):
            continue  # anger, not an opt-out
        elif _GENERIC_STOP.search(clause) and verdict == "none":
            verdict, rule = "unknown", "OPT-AMBIG-01"
        elif _MAT_PHRASE.search(clause) and verdict == "none":
            verdict, rule = "unknown", "OPT-AMBIG-02"  # "mat bhejo": messages, or the parcel?
    return verdict, rule


_YES = frozenset(
    """yes yeah yep yup correct right ok okay k sure confirm confirmed done fine
    haan han haa hanji haanji sahi sahee theek thik bilkul pakka
    हाँ हां हाँजी सही ठीक बिल्कुल पक्का
    ஆம் ஆமாம் சரி
    అవును ఔను సరే
    ಹೌದು ಸರಿ 👍 ✅""".split()
)
# Strong words mean "no" wherever they appear. Weak ones ("nahi") also appear in ordinary
# sentences ("ghar pe nahi tha"), so they only count when the reply is short or opens with them.
_NO_STRONG = frozenset("""wrong incorrect galat गलत தவறு சரியில்லை சரியல்ல తప్పు ತಪ್ಪು 👎 ❌""".split())
_NO_WEAK = frozenset("""no nope nah nahi nahin nai नहीं नही இல்லை இல்ல లేదు కాదు ಇಲ್ಲ ಅಲ್ಲ""".split())
_NEGATORS = frozenset({"not", "isn't", "isnt", "nahi", "nahin", "nai", "नहीं", "नही", "இல்லை", "లేదు", "ಇಲ್ಲ"})


def detect_confirmation(text: str) -> tuple[Confirmation, str]:
    flat = normalize(text).lower()
    tokens = [t for t in (w.strip(".,;:!?()\"'।") for w in flat.split()) if t]
    yes = no = False
    for i, tok in enumerate(tokens):
        if tok in _YES or (tok == "ji" and len(tokens) == 1):
            negated = any(t in _NEGATORS for t in tokens[i + 1 : i + 3]) or (
                i > 0 and tokens[i - 1] in _NEGATORS
            )
            if negated:
                no = True  # "sahi nahi hai", "not correct"
            else:
                yes = True
        elif tok in _NO_STRONG or (tok in _NO_WEAK and (i == 0 or len(tokens) <= 3)):
            no = True
    if yes and no:
        return UNKNOWN, "CONF-MIXED-01"
    if yes:
        return "yes", "CONF-YES-01"
    if no:
        return "no", "CONF-NO-01"
    return UNKNOWN, "CONF-NONE-01"
