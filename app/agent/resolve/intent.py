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
    r"(?<![\w\-])(?:stop|stopp|unsubscribe|opt[\s\-]?out"
    r"|(?:band|bandh|बंद)\s+(?:karo|kar\s?do|kardo|kro|kijiye|kijie|kijiyega|kariye|karein|kare|kar\s?dijiye"
    r"|kar\s?dein|करो|कर\s?दो|कीजिए|कीजिये|कीजिएगा|करें|करिए|कर\s?दीजिए|कर\s?दें)"
    r"|रोको|रोकिए|நிறுத்த\w*|நிறுத்து\w*|ఆపండి|ఆపు\w*|ನಿಲ್ಲಿಸ\w*)(?![\w])",
    regex.I,
)
_MAT_VERB = (  # plain and polite forms of "send" and "do": bhejo, bhejiye, bhejiyega, bhejein, kijiye, karein
    r"bhej\w*|kar\w*|kij\w*|भेज\w*|कर\w*|कीज\w*"
)
_MAT_PHRASE = regex.compile(rf"(?<![\w])(?:mat|na|मत|न)\s+(?:{_MAT_VERB})(?![\w])", regex.I)
_OBJ_NOUN = regex.compile(
    r"(?<![\w])(?:messages?|msgs?|sms|texts?|texting|whatsapp|calls?|calling|messaging|contact|notifications?"
    r"|संदेश|मैसेज|मेसेज|कॉल|செய்தி|மெசேஜ்|குறுஞ்செய்தி|அழைப்பு|கால்|మెసేజ్|సందేశ\w*|కాల్|ಸಂದೇಶ|ಮೆಸೇಜ್|ಕರೆ)",
    regex.I,
)
_OBJ_VERB = regex.compile(r"(?<![\w])(?:bhejna|bhejne|bhejana|bhejo|भेजना|भेजने|भेजो)(?![\w])", regex.I)
# "Don't message me" in the forms people actually write. English is a complete phrase; the others
# need a message noun in the same clause so that "don't bother me" (anger) is NOT an opt-out.
_FILL = r"(?:any|more|further|other|of|your|these|those|such|the|all)"  # words between "no" and the noun
_NEG_EN = regex.compile(
    r"(?<![\w])(?:(?:do\s*not|don'?t|dont|never)\s+(?:(?:ever|again|please|kindly)\s+)*"
    r"(?:send|message|msg|text|contact|call|whatsapp|ping|sms)"
    rf"|no\s+(?:{_FILL}\s+)+(?:messages?|msgs?|texts?|calls?|sms)"
    r"|no\s+(?:messages?|calls?)\s+(?:and|or|&)\s+no\s+(?:messages?|msgs?|texts?|calls?|sms)"
    rf"|(?:do\s*not|don'?t|dont)\s+want\s+(?:{_FILL}\s+)*(?:messages?|msgs?|texts?|calls?|sms)"
    r"|remove\s+(?:my\s+number|me\s+from))(?![\w])",
    regex.I,
)
_NEG_WANT = regex.compile(r"(?<![\w])(?:nahi|nahin|nhi|नहीं|नही)\s+(?:chahiye|chahie|चाहिए)(?![\w])", regex.I)
_NEG_NATIVE = regex.compile(
    r"அனுப்பாதீ\w*|அனுப்பாதே|பண்ணாதீ\w*|செய்யாதீ\w*|வேண்டாம்\w*"  # Tamil
    r"|చేయకండి|చేయొద్దు|చేయవద్దు|పంపకండి|పంపొద్దు|వద్దు\w*"  # Telugu
    r"|ಮಾಡಬೇಡಿ|ಕಳುಹಿಸಬೇಡಿ|ಕಳಿಸಬೇಡಿ|ಬೇಡ\w*"  # Kannada
)
_DAYWORD = regex.compile(
    r"(?<![\w])(?:kal|parso|aaj|abhi|tomorrow|today|tonight|morning|afternoon|evening|subah|dopahar|shaam|raat"
    r"|कल|परसों|आज|अभी|सुबह|दोपहर|शाम|रात)(?![\w])"
    r"|நாளை|இன்று|காலை|மதியம்|மாலை|இரவு|రేపు|ఈ రోజు|ఉదయం|సాయంత్రం|ನಾಳೆ|ಇಂದು|ಬೆಳಿಗ್ಗೆ|ಸಂಜೆ",
    regex.I,
)
_CONDITION = regex.compile(r"(?<![\w])(?:before|after|between|till|until|tak|se\s+pehle)(?![\w])", regex.I)
_ANGER_STOP = regex.compile(
    r"(?<![\w])stop\s+(?:wasting|being|acting|talking|lying|cheating|harassing|this|it)(?![\w])", regex.I
)
_NEGATED_STOP = regex.compile(
    r"(?<![\w])(?:don'?t|do\s+not|never|mat|nahi|nahin)\s+(?:\w+\s+)?(?:stop|band|रोको)(?![\w])", regex.I
)


# Not an opt-out: asking to be reached another way ("don't call, message me") or not to reach someone else
# ("don't message my wife"). A third party in the clause, with no "me" in it, means the clause is about them.
_REL_EN = (
    r"wife|husband|mother|father|mom|dad|son|daughter|brother|sister|friend|neighbou?r|boss|colleague|uncle"
    r"|aunt|cousin"
)
_REL_HG = r"biwi|patni|pati|bhai|bhaiya|behen|didi|mummy|papa|maa|beta|beti|dost|padosi|wife|husband|boss"
_REL_HI = r"पत्नी|बीवी|पति|भाई|बहन|मम्मी|पापा|माँ|मां|बेटा|बेटी|दोस्त|पड़ोसी"
_REL_TA = r"மனைவி|கணவர்|அம்மா|அப்பா|அண்ணன்|தம்பி|அக்கா|தங்கை|நண்பர்|பாட்டி|தாத்தா"
# Only a MARKED mention is a third party: "my brother", "bhai ko", "भाई को", "தம்பிக்கு". A bare "bhai",
# "brother" or "தம்பி" is how people address us, so the clause stays about the customer. In doubt: STOP.
_THIRD = regex.compile(
    rf"(?<![\w])(?:my|his|her|their)\s+(?:{_REL_EN})(?![\w])|(?<![\w])(?:him|her|them)(?![\w])"
    rf"|(?<![\w])(?:meri|mere|meray|uski|uske|unki|unke)\s+(?:{_REL_HG})(?![\w])"
    rf"|(?<![\w])(?:{_REL_HG})\s+ko(?![\w])|(?<![\w])(?:usko|unko|inko|isko)(?![\w])"
    rf"|(?:मेरी|मेरे|उसकी|उसके|उनकी|उनके)\s+(?:{_REL_HI})|(?:{_REL_HI})\s+(?:को|के\s+पास)(?![\w])"
    r"|उन्हें|उसे|उनको|उसको|इनको"
    rf"|(?:என்|அவர்|அவள்)\s+(?:{_REL_TA})|(?:{_REL_TA})[\u0B80-\u0BFF]{{0,3}}?(?:க்கு|ுக்கு|ிடம்)"
    r"|அவருக்கு|அவளுக்கு|அவர்களுக்கு",
    regex.I,
)
_FIRST = regex.compile(
    r"(?<![\w])(?:me|us|mujhe|muje|mereko|मुझे|मेरे\s+को)(?![\w])|எனக்கு|என்னை|எங்களுக்கு", regex.I
)
_ANY_NEG = regex.compile(
    r"(?<![\w])(?:don'?t|do\s+not|dont|never|not|no|stop|nahi|nahin|mat|na|band|न|मत|नहीं|बंद)(?![\w])"
    r"|ாதீ|ாதே|வேண்டாம்|இல்லை|நிறுத்",
    regex.I,
)
_CALL_NOUN = regex.compile(r"(?<![\w])(?:calls?|calling|phone)(?![\w])|कॉल|கால்|அழைப்பு", regex.I)
_SEND_ME = regex.compile(
    r"(?<![\w])(?:message|msg|text|whatsapp|sms|ping)\s+(?:me|us)(?![\w])"
    r"|(?<![\w])send\s+(?:me|us)(?![\w])"
    r"|(?<![\w])(?:mujhe|muje|mereko|mere\s+ko)\b.*(?:bhej\w*|kar\w*|kij\w*)"
    r"|(?:मुझे|मेरे\s+को).*(?:भेज\w*|कर\w*|कीज\w*)"
    r"|எனக்கு.*(?:அனுப்பு\w*|பண்ணு\w*|செய்யுங்க\w*)"
    r"|(?:செய்தி|மெசேஜ்|குறுஞ்செய்தி).*(?:அனுப்புங்க\w*|அனுப்பவும்|பண்ணுங்க\w*)"
    r"|(?:संदेश|मैसेज|मेसेज).*(?:भेजिए|भेजिये|भेजो|भेजें|करो|कीजिए)"
    r"|(?<![\w])(?:message|msg|whatsapp|sms)\s+(?:bhejo|bhejiye|karo|kijiye|kar\s?do)(?![\w])",
    regex.I,
)


def _about_someone_else(clause: str) -> bool:
    return bool(_THIRD.search(clause)) and not _FIRST.search(clause)


def _wants_messages(clause: str) -> bool:
    """A clause that asks to be messaged: no negation, no call word, "message me" in some form."""
    return not _ANY_NEG.search(clause) and not _CALL_NOUN.search(clause) and bool(_SEND_ME.search(clause))


def _says_dont_message(clause: str) -> bool:
    if _NEG_EN.search(clause):
        return True
    has_noun = bool(_OBJ_NOUN.search(clause))
    return has_noun and bool(
        _MAT_PHRASE.search(clause) or _NEG_WANT.search(clause) or _NEG_NATIVE.search(clause)
    )


def detect_opt_out(text: str) -> tuple[OptOut, str]:
    """Returns the verdict and the rule id that decided it."""
    flat = normalize(text)
    if "".join(ch for ch in flat.lower() if ch.isalpha()) in _EXACT_STOP:
        return "opt_out", "OPT-EXACT-01"
    verdict: OptOut = "none"
    rule = "OPT-NONE-01"
    clauses = [c for c in _CLAUSE.split(flat) if c.strip()]
    prefers_messages = any(_wants_messages(c) for c in clauses)
    for clause in clauses:
        if _about_someone_else(clause):
            continue  # "don't message my wife": not about the customer
        has_obj = bool(_OBJ_NOUN.search(clause) or _OBJ_VERB.search(clause))
        if _NEGATED_STOP.search(clause):
            verdict, rule = ("unknown", "OPT-NEG-01") if verdict == "none" else (verdict, rule)
        elif _GENERIC_STOP.search(clause) and has_obj:
            return ("none", "OPT-CHANNEL-01") if prefers_messages else ("opt_out", "OPT-STOP-01")
        elif _says_dont_message(clause):
            if _CONDITION.search(clause):
                continue  # "don't call before 6": a preference about timing, not an opt-out
            if _DAYWORD.search(clause):
                if verdict == "none":  # "don't call tomorrow": a person reads it, we do not guess
                    verdict, rule = "unknown", "OPT-TEMPORAL-01"
                continue
            return ("none", "OPT-CHANNEL-01") if prefers_messages else ("opt_out", "OPT-DIRECT-01")
        elif _ANGER_STOP.search(clause):
            continue  # anger, not an opt-out
        elif _GENERIC_STOP.search(clause) and verdict == "none":
            verdict, rule = "unknown", "OPT-AMBIG-01"
        elif _MAT_PHRASE.search(clause) and verdict == "none":
            verdict, rule = "unknown", "OPT-AMBIG-02"  # "mat bhejo": messages, or the parcel?
    return verdict, rule


_YES = frozenset(
    """y yes yeah yep yup correct right ok okay k sure confirm confirmed done fine
    haan han haa hanji haanji sahi sahee theek thik bilkul pakka
    हाँ हां हाँजी सही ठीक बिल्कुल पक्का
    ஆம் ஆமாம் சரி
    అవును ఔను సరే
    ಹೌದು ಸರಿ 👍 ✅""".split()
)
# Strong words mean "no" wherever they appear. Weak ones ("nahi") also appear in ordinary
# sentences ("ghar pe nahi tha"), so they only count when the reply is short or opens with them.
_NO_STRONG = frozenset("""wrong incorrect galat गलत தவறு சரியில்லை சரியல்ல తప్పు ತಪ್ಪು 👎 ❌""".split())
_NO_WEAK = frozenset("""no nope nah nahi nahin nai नहीं नही இல்லை இல்ல లేదు కాదు ಇಲ್ಲ ಅಲ್ಲ வேண்டாம் వద్దు ಬೇಡ""".split())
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
