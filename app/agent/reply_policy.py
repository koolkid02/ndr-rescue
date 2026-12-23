"""Who writes the reply: the model (FREE), the model plus a fixed question (MIXED), or fixed text (FIXED).

Pure functions. The model's one call returns the intent and a text; this module decides whether the text may
be used and in which shape. Code checks the text and falls back to the fixed reply on any doubt: the text is
never trusted, and a customer never sees it unless every check passes.

  FREE   the model writes the whole reply: greetings, "who are you", "is this a scam", complaints, anger,
         off-topic and general questions. It must end by steering back to the pending question (a question).
  MIXED  the model writes one warm line; code adds the fixed question (day, slot or a missing detail).
  FIXED  confirmations, done, return, payment, STOP, refunds and discounts, anything with an address.
"""

from __future__ import annotations

from enum import StrEnum

import regex

from app.privacy.scripts import detect_language, normalize

MAX_WORDS = 40
MAX_FREE_IN_A_ROW = 2


class Policy(StrEnum):
    FREE = "free"
    MIXED = "mixed"
    FIXED = "fixed"


# Reply keys that are questions the model's text may lead into or replace. Everything else is FIXED:
# confirm, propose, done, rto, payment writes, opt-out, concessions, handoff and every address key.
_FREE_KEYS = frozenset({"clarify", "ask_when", "ask_day", "ask_slot", "offer_prepaid", "offer_options"})
# MIXED: the fixed question that follows the model's line, by the key we would have sent.
QUESTION_FOR = {
    "clarify": "ask_when",
    "ask_when": "ask_when",
    "ask_day": "ask_day",
    "ask_slot": "ask_slot",
    "ask_ampm": "ask_ampm",
}
_MODEL_LANGS = frozenset({"en", "hinglish", "hi", "ta"})  # Telugu and Kannada replies stay fixed for now


def choose(
    key: str,
    *,
    has_text: bool,
    chat: bool,
    language: str | None,
    address_case: bool,
    free_streak: int,
    repeated: bool,
    free_allowed: bool = False,
) -> Policy:
    """The policy for this reply. `address_case` is an ADDRESS_ISSUE case or an address in the message;
    `repeated` is a question we already asked (the shorter wording): that is never the model's."""
    if not has_text or address_case or repeated or (language or "en") not in _MODEL_LANGS | {"unknown"}:
        return Policy.FIXED
    if key in _FREE_KEYS and chat and free_allowed:
        return (
            Policy.FREE if free_streak < MAX_FREE_IN_A_ROW else Policy.FIXED
        )  # two in a row: the fixed question
    if key in QUESTION_FOR:
        return Policy.MIXED
    return Policy.FIXED


# --------------------------------------------------------------------------- checking the text

_BRACES = regex.compile(r"[{}<>\[\]]")
_LINK = regex.compile(r"https?:|www\.|://|\.com\b|\.in\b|\.co\b|\.app\b|bit\.ly|@", regex.I)
_DIGIT = regex.compile(r"\d")
_DATE_WORDS = regex.compile(
    r"(?<![\w])(?:today|tomorrow|tonight|yesterday|monday|tuesday|wednesday|thursday|friday|saturday|sunday"
    r"|january|february|march|april|june|july|august|september|october|november|december|morning|afternoon"
    r"|evening|kal|parso|aaj|subah|dopahar|shaam|raat|somvar|mangalvar|budhvar|guruvar|shukravar|shanivar"
    r"|ravivar)(?![\w])"
    r"|कल|परसों|आज|सुबह|दोपहर|शाम|रात|सोमवार|मंगलवार|बुधवार|गुरुवार|शुक्रवार|शनिवार|रविवार"
    r"|நாளை|இன்று|காலை|மதியம்|மாலை|இரவு|திங்கள்|செவ்வாய்|புதன்|வியாழன்|வெள்ளி|சனி|ஞாயிறு",
    regex.I,
)
_MONEY = regex.compile(r"₹|\brs\.?\s|\binr\b|rupee|rupay|रुपये|रुपए|ரூபாய்|பணம்", regex.I)
_PROMISE = regex.compile(
    r"refund|discount|free|cashback|offer|compensat|waive|guarantee|promise|voucher|coupon|reimburs"
    r"|रिफंड|छूट|मुफ्त|मुफ़्त|डिस्काउंट|वादा|गारंटी|वापस\s+पैसे|தள்ளுபடி|இலவசம்|உறுதிமொழி|பணம்\s+திரும்ப",
    regex.I,
)
_DONE = regex.compile(
    r"booked|confirmed|scheduled|rescheduled|arranged|cancel+ed|\bdone\b|completed|updated|processed|registered"
    r"|all set|taken care|sorted|\bhave (?:noted|set|made)\b|book ho"
    r"|ho gaya|ho gayi|ho gaye|confirm ho|kar diya"
    r"|बुक|हो गया|हो गई|हो गए|कन्फर्म|पक्का\s+हो|रद्द|कर दिया|"
    r"பதிவு\s+செய்யப்பட்ட|முடிந்தது|உறுதி\s+செய்யப்பட்ட|ரத்து\s+செய்யப்பட்ட|செய்துவிட்டேன்",
    regex.I,
)
_ASKS_PII = regex.compile(
    r"address|pin\s?code|\bpin\b|phone|mobile|\bupi\b|\botp\b|aadhaar|\bcard\b|account|password"
    r"|your name|landmark"
    r"|पता|पिन|फोन|मोबाइल|नाम बताइए|முகவரி|பின்கோடு|தொலைபேசி",
    regex.I,
)
_SENTENCE_END = regex.compile(r"[.!।?]")

# What the model's text may NOT do (it may only show empathy, say it is the brand's automated delivery
# assistant, say the message is genuine, and ask the pending question). Word lists, so each is generous.
_COMMIT = regex.compile(
    # English
    r"(?<![\w])(?:will|won['’]?t|going\s+to|gonna|shall\s+(?:arrange|send|call|make|ensure|check)|let\s+me|"
    r"i\s+(?:can|promise|assure|ensure|guarantee|have|did))(?![\w])|['’]ll(?![\w])|(?<![\w])(?:i|we|you)['’]ve(?![\w])"
    r"|(?<![\w])we\s+(?:can|have|are\s+(?:able|working|looking|checking))(?![\w])"
    # Hinglish: first person, and "done" forms
    r"|(?<![\w])(?:maine|humne|hamne)(?![\w])|(?<![\w])\w*(?:unga|ungi|enge)(?![\w])"
    r"|(?<![\w])(?:kar|ho|kiya|de|le)\s+(?:diya|di|li|liya|gaya|gayi|gaye|dena|denge|lenge|jayega|jayegi|jayenge)(?![\w])"
    r"|(?<![\w])(?:note|dekh|dekhte|sambhal)\w*\s+(?:kar|rahe|raha|rahi)\w*"
    # Hindi
    r"|मैंने|हमने|ूँगा|ूंगा|ूँगी|ूंगी|ेंगे(?![\w])|ेंगी(?![\w])|कर\s*(?:दिया|दी|ली|लिया|दिए)|हो\s*(?:गया|गई|गए)|दर्ज"
    r"|बता\s*दिया|(?:कर|रही|रहा|रहे)\s+(?:रहा|रही|रहे)?\s*है(?![\w])"
    # Tamil: I/we will, I/we did, I/we am doing
    r"|வேன்(?![\w])|வோம்(?![\w])|கிறேன்(?![\w])|கிறோம்(?![\w])|தேன்(?![\w])|தோம்(?![\w])|விட்டேன்|பதிவு\s*செய்"
    r"|வருவார்|தெரிவிக்கப்பட்ட|கொண்டிருக்கிற",
    regex.I,
)
_CLAIM = regex.compile(
    r"(?<![\w])(?:parcel|package|packet|shipment|consignment|courier|rider|driver|delivery\s?(?:boy|man|agent|"
    r"partner|person|executive)|manager|supervisor|executive|team|staff|warehouse|hub|dispatch\w*|logistics|"
    r"colleagues?|department|officials?|our\s+people|saman|samaan|bhaiya|on\s+the\s+way|out\s+for\s+delivery"
    r"|arrived|reached|delayed|lost|damaged|returned|stuck)(?![\w])"
    r"|पार्सल|सामान|पैकेट|कूरियर|मैनेजर|प्रबंधक|टीम|स्टाफ|कर्मचारी|गोदाम|अधिकारी|बॉय"
    r"|பார்சல்|பொருள்|கூரியர்|மேலாளர்|குழு|டீம்|ஊழியர்|கிடங்கு|அதிகாரி|பணியாளர்",
    regex.I,
)
_MONEY_ANY = regex.compile(
    r"(?<![\w])(?:money|cash|pay(?:s|ing|ment|ments|able)?|paid|charge[sd]?|fees?|costs?|price[sd]?|extra|rupees?|rs"
    r"|refund\w*|wallet|credit|debit|bills?|amount|deposit|cheap|expensive|paisa|paise|paisay|rupay|rupaye|kharcha"
    r"|shulk|bhugtan|kimat|daam|wapas)(?![\w])"
    r"|पैसे|पैसा|रुपये|रुपए|शुल्क|कीमत|दाम|भुगतान|चार्ज|अतिरिक्त|खर्च|वापसी|नकद|कैश|वापस"
    r"|பணம்|காசு|கட்டணம்|விலை|தொகை|செலவு|கூடுதல்|ரூபாய்|செலுத்த|திரும்ப",
    regex.I,
)
_HUMAN = regex.compile(
    r"(?<![\w])(?:human|real\s+person|live\s+person|actual\s+person|a\s+person|man|woman|boy|girl|my\s+name|call\s+me"
    r"|not\s+a\s+(?:bot|robot|machine|ai)|insaan|insan|aadmi|banda|bandi|ladki|ladka|mera\s+naam"
    r"|bot\s+nahi|robot\s+nahi)(?![\w])"
    r"|इंसान|इन्सान|आदमी|व्यक्ति|मेरा\s+नाम|बॉट\s+नहीं|रोबोट\s+नहीं|मानव|मनुष्य|लड़की|लड़का"
    r"|மனிதர்|மனிதன்|என்\s+பெயர்|நபர்|ரோபோ\s+இல்லை|ஆண்|பெண்",
    regex.I,
)
_ASSISTANT = regex.compile(r"assistant|सहायक|உதவியாளர்", regex.I)
_SELF = regex.compile(
    r"(?<![\w])(?:i\s+am|i['’]m|this\s+is\s+(?:the|a|an|your)|main\b.*\bhoon|mai\b.*\bhoon)(?![\w])"
    r"|मैं.*(?:हूँ|हूं)|நான்",
    regex.I,
)
_FEEL_FREE = regex.compile(r"feel\s+free", regex.I)


def _language_ok(text: str, language: str | None) -> bool:
    seen = detect_language(text)
    if language == "hi":
        return seen == "hi"
    if language == "ta":
        return seen == "ta"
    return seen in ("en", "hinglish", "unknown")  # English, Hinglish, or not yet known: Latin script only


def reject_reason(text: str | None, language: str | None, policy: Policy) -> str | None:
    """None if the model's text may be sent in this shape, else a short code (never the text itself)."""
    if not text or not text.strip():
        return "empty"
    flat = normalize(text).strip()
    if len(flat.split()) > MAX_WORDS:
        return "too_long"
    scan = _FEEL_FREE.sub("feel", flat)  # "feel free to ask" is polite; "free delivery" is a promise
    checks = (
        ("braces", _BRACES), ("link", _LINK), ("money", _MONEY), ("money", _MONEY_ANY),
        ("digit", _DIGIT), ("date_word", _DATE_WORDS),
        ("promise", _PROMISE), ("done_claim", _DONE), ("commitment", _COMMIT), ("claim", _CLAIM),
        ("human", _HUMAN), ("asks_pii", _ASKS_PII),
    )  # fmt: skip
    for code, rx in checks:
        if rx.search(scan):
            return code
    if _SELF.search(scan) and not _ASSISTANT.search(scan):
        return "identity"  # it may say who it is, and only that it is the delivery assistant
    if not _language_ok(flat, language):
        return "wrong_language"
    if policy is Policy.FREE and not flat.rstrip(" \"'”)").endswith("?"):
        return "no_steer_back"  # a free reply must end by asking the pending question
    if policy is Policy.MIXED and ("?" in flat or "\n" in flat or len(_SENTENCE_END.findall(flat)) > 1):
        return "not_one_line"  # code adds the question; the model gives one line
    return None
