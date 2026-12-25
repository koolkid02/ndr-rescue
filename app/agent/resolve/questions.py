"""Questions the customer asks about the order, and "that is not what happened" (a dispute of the attempt).

Local rules in English, Hinglish, Hindi and Tamil, so they work with no model and in address cases, where no
customer text reaches a model. The answer is written by code from the order and the TMS, never by a model: a
guess about an address or a driver is worse than "we do not have that". Native-script cues need a native
speaker's check.
"""

# ruff: noqa: E501
from __future__ import annotations

from typing import Literal

import regex

from app.privacy.scripts import normalize

InfoQ = Literal[
    "none", "address", "when_came", "why_failed", "who_refused", "what_ordered", "how_much", "where_is",
    "when_arrive", "courier", "driver",
]  # fmt: skip

_B = r"(?<![\w])"
_E = r"(?![\w])"


def _rx(*parts: str) -> regex.Pattern[str]:
    return regex.compile("|".join(parts), regex.I)


# checked in this order: the more specific question first
_QUESTIONS: list[tuple[InfoQ, regex.Pattern[str]]] = [
    (
        "driver",
        _rx(
            rf"{_B}(?:driver|rider|courier|delivery\s*(?:boy|guy|man|person|agent|executive|partner))(?:'?s)?\s+(?:phone\s+)?(?:number|no\.?|phone|contact|mobile)",
            rf"{_B}(?:number|phone|contact|mobile)\s+(?:of|for)\s+(?:the\s+|your\s+)?(?:driver|rider|courier|delivery\s*(?:boy|guy|man|person|agent))",
            rf"{_B}(?:driver|rider|delivery\s*boy|courier\s*boy)\s+(?:ka|ki|ke)\s+(?:number|no|phone|contact|mobile)",
            r"(?:ड्राइवर|डिलीवरी\s*बॉय|डिलीवरी\s*वाले|राइडर|कूरियर\s*वाले)\s+(?:का|की|के)\s+(?:नंबर|फोन|मोबाइल)",
            r"(?:டிரைவர்|டெலிவரி\s*பாய்|கூரியர்)\s*(?:எண்|நம்பர்|போன்|தொலைபேசி)|டிரைவர்\s+(?:நம்பர்|எண்)",
        ),
    ),
    (
        "courier",
        _rx(
            rf"{_B}(?:which|what)\s+(?:courier|delivery|shipping|logistics)\s*(?:company|service|partner|firm|agency)?",
            rf"{_B}(?:which|what)\s+(?:company|firm|agency)\s+(?:is|was)\s+(?:this|it|delivering|the\s+courier)",
            rf"{_B}(?:who|which)\s+(?:is|was)\s+(?:the\s+|my\s+)?courier",
            rf"{_B}courier\s+(?:name|company|partner|service)",
            rf"{_B}(?:kaun\s*sa|konsa|kaunsa|kis|kaun)\s+courier",
            rf"{_B}courier\s+(?:kaun|kaunsa|konsa|kya)",
            r"(?:कौन\s*से?|कौन\s*सा|कौन\s*सी|किस|कौन)\s+(?:डिलीवरी\s+)?(?:कूरियर|कंपनी)|कूरियर\s+(?:कौन|कौन\s*सा|का\s+नाम)",
            r"எந்த\s+கூரியர்|கூரியர்\s+(?:யார்|எது|பெயர்)",
        ),
    ),
    (
        "who_refused",
        _rx(
            rf"{_B}(?:who|whom)\s+(?:refused|rejected|declined|said\s+no|did\s+not\s+accept|didn'?t\s+accept)",
            rf"{_B}(?:who|whom)\b[^.?!]{{0,25}}\b(?:didn'?t|did\s+not|don'?t|do\s+not|wouldn'?t|would\s+not|won'?t)\s+(?:want|accept|take|need|receive)",
            rf"{_B}(?:kisne|kisko|kon|kaun)\s+(?:mana|inkaar|refuse|reject|mana\s+kiya)",
            rf"{_B}kisne\s+(?:mana|refuse|reject|inkaar|lene\s+se)",
            r"(?:किसने|कौन)\s+(?:मना|इनकार|रिफ्यूज|रिजेक्ट)|किसने\s+(?:लेने\s+से|मना)",
            r"யார்\s+(?:மறுத்த\w*|ஏற்க\w*|வேண்டாம்)",
        ),
    ),
    (
        "address",
        _rx(
            rf"{_B}(?:which|what)\s+address",
            rf"{_B}(?:tell|show|give|share|confirm|say|read)\b[^.?!]{{0,25}}\baddress\b[^.?!]{{0,40}}(?:deliver|send|sent|try|tried|trying|attempt|went|go|gone|use|used|have|has|had|took|take|taken)",
            rf"{_B}address\b[^.?!]{{0,30}}\b(?:you|they|he|the\s+(?:courier|driver))\s+(?:were|was|are|had|have|did|went|used|tried|came)",
            rf"{_B}(?:to|at)\s+(?:which|what)\s+address",
            rf"{_B}where\s+did\s+(?:you|he|they|the\s+(?:courier|driver))\s+(?:deliver|send|go|come|try)",
            rf"{_B}address\s+(?:did|do|have|was)\s+(?:you|they|he)\s+(?:deliver|send|use|try|go)",
            rf"{_B}(?:kaun\s*s[aei]|kons[aei]|kis)\s+(?:address|pate|pata|pate\s+par)",
            rf"{_B}(?:kahan|kidhar)\s+(?:deliver|bheja|bheje|gaye|gaya|aaye|aaya|gae)",
            rf"{_B}(?:address|pata)\s+(?:kya|kaun\s*sa)\s+(?:tha|hai|use|liya)",
            r"(?:कौन\s*से?|कौन\s*सा|कौन\s*सी|किस)\s+(?:पते|पता|एड्रेस|पते\s+पर)|(?:कहाँ|कहां|किधर)\s+(?:डिलीवर|भेजा|गए|गया|आए|आया)",
            r"எந்த\s+முகவரி\w*|முகவரிக்கு\s+(?:அனுப்பி\w*|டெலிவரி)",
        ),
    ),
    (
        "when_came",
        _rx(
            rf"{_B}when\s+(?:did|have)\s+(?:you|he|they|the\s+(?:courier|driver)|anyone|someone)\s+(?:come|came|visit|visited|try|tried|call|called|attempt|attempted|deliver|go|arrive)",
            rf"{_B}(?:what\s+time|which\s+(?:day|date)|at\s+what\s+time)\s+(?:did|was)\s+(?:you|he|they|the\s+(?:courier|driver)|it|this)",
            rf"{_B}(?:when|what\s+time)\s+was\s+(?:the|this|that)\s+(?:attempt|visit|delivery\s+attempt)",
            rf"{_B}(?:kab|kitne\s+baje|kis\s+din)\s+(?:aaye|aaya|aae|aayi|ayi|gaye|gaya|try|call|attempt|bheja|aaye\s+the|aaya\s+tha)",
            r"(?:कब|कितने\s+बजे|किस\s+दिन)\s+(?:आए|आया|आये|आई|गए|गया|कॉल|कोशिश)",
            r"(?:எப்போது|எத்தனை\s+மணிக்கு|எந்த\s+நாள்)\s+வந்த\w*",
        ),
    ),
    (
        "what_ordered",
        _rx(
            rf"{_B}what\s+(?:did\s+i|have\s+i|had\s+i)\s+order",
            rf"{_B}what\s+(?:is|was|'s)\s+(?:in\s+)?(?:the|this|my)\s+(?:order|parcel|package|shipment|delivery)",
            rf"{_B}what(?:'s|\s+is)\s+in\s+(?:it|the\s+(?:parcel|package|box))",
            rf"{_B}(?:which|what)\s+(?:item|product|thing)",
            rf"{_B}(?:maine|mene|main)\s+(?:kya|kaunsa|konsa)\s+(?:order|mangaya|manga)",
            rf"{_B}(?:kya|kaunsa|konsa|kaun\s*sa)\s+(?:order|item|saman|samaan|product|cheez)(?:\s+(?:tha|hai|kiya))?",
            rf"{_B}order\s+(?:mein|me)\s+kya",
            r"मैंने\s+क्या\s+(?:ऑर्डर|आर्डर|मंगाया)|(?:कौन\s*सा|क्या)\s+(?:सामान|आइटम|प्रोडक्ट|ऑर्डर)|ऑर्डर\s+में\s+क्या",
            r"நான்\s+என்ன\s+(?:ஆர்டர்|வாங்க\w*)|என்ன\s+ஆர்டர்|எந்த\s+(?:பொருள்|ஆர்டர்)|பார்சலில்\s+என்ன",
        ),
    ),
    (
        "how_much",
        _rx(
            rf"{_B}how\s+much",
            rf"{_B}what(?:'s|\s+is|\s+was)\s+the\s+(?:amount|price|cost|total|bill|cod)",
            rf"{_B}amount\s+(?:due|to\s+pay|to\s+be\s+paid)",
            rf"{_B}(?:kitna|kitne)\s+(?:paisa|paise|rupay\w*|amount|dena|payment|hua|hai|pay|dene)",
            rf"{_B}(?:kitna|kitne)\s+(?:rupay\w*|paise)",
            rf"{_B}(?:amount|price|rate)\s+(?:kitna|kya)",
            r"कितना\s+(?:पैसा|पैसे|देना|अमाउंट|रुपये|है)|कितने\s+(?:पैसे|रुपये)|अमाउंट\s+कितना",
            r"எவ்வளவு|தொகை\s+(?:என்ன|எவ்வளவு)",
        ),
    ),
    (
        "why_failed",
        _rx(
            rf"{_B}why\s+(?:did|was|has|have|is|wasn'?t|couldn'?t|could(?:\s+not)?|didn'?t|did\s+not)\b[^.?!]{{0,40}}(?:fail|deliver|attempt|unsuccessful|come|reach|return|miss)\w*",
            rf"{_B}why\s+(?:was|is)\s+(?:it|this|my\s+(?:order|parcel|delivery))\s+(?:not\s+)?(?:delivered|failed|returned|undelivered|cancelled|held)",
            rf"{_B}what\s+(?:was|is|'s)\s+(?:the\s+)?(?:reason|problem|issue|matter)",
            rf"{_B}what\s+(?:happened|went\s+wrong)",
            rf"{_B}(?:reason|wajah|karan)\s+(?:kya|bataiye|batao)",
            rf"{_B}(?:delivery|parcel|order)\s+(?:kyun|kyu|kyon)\s+(?:fail|nahi|nhi|cancel|wapas)",
            rf"{_B}(?:kyun|kyu|kyon)\s+(?:fail|nahi\s+(?:hui|hua|pahuncha|aaya)|wapas)",
            rf"{_B}(?:kya|kaun\s*sa)\s+(?:problem|dikkat|reason|wajah|hua|samasya)(?:\s+(?:thi|hai|hui))?",
            r"(?:डिलीवरी|पार्सल|ऑर्डर)\s+क्यों\s+(?:फेल|नहीं|वापस)|क्यों\s+(?:फेल|नहीं\s+(?:हुई|हुआ|पहुँचा|आया))",
            r"क्या\s+(?:हुआ|वजह|कारण|समस्या|दिक्कत|परेशानी)",
            r"ஏன்\s+(?:டெலிவரி|வரவில்லை|தோல்வி|ஆகவில்லை|வந்து\s+சேரவில்லை)|(?:டெலிவரி|பார்சல்)\s+ஏன்|என்ன\s+(?:காரணம்|பிரச்சனை|ஆச்சு|ஆனது)",
        ),
    ),
    (
        "where_is",
        _rx(
            rf"{_B}where(?:\s+is|'s|\s+are|\s+did)\s+(?:my|the|it|this|that)(?:\s+(?:parcel|order|package|shipment|delivery|item|items|stuff|product|goods|box|things))?",
            rf"{_B}where\s+(?:has\s+)?(?:it|my\s+\w+)\s+(?:gone|reached|got|stuck)",
            rf"{_B}track(?:ing)?\s+(?:my|the|it|number|id|link|status)",
            rf"{_B}(?:parcel|order|package|saman|samaan|delivery|item|cheez|product)\s+(?:\w+\s+){{0,2}}(?:kahan|kidhar)(?:\s+(?:hai|tak|pahuncha))?",
            rf"{_B}(?:kahan|kidhar)\s+(?:hai|tak\s+pahuncha|atka)\s+(?:mera|meri|ye|yeh|order|parcel)?",
            rf"{_B}mera\s+(?:parcel|order|saman|samaan)\s+(?:kahan|kidhar)",
            r"(?:मेरा|मेरी)\s+(?:पार्सल|ऑर्डर|सामान)\s+(?:कहाँ|कहां|किधर)|(?:पार्सल|ऑर्डर|सामान)\s+(?:कहाँ|कहां|किधर)",
            r"(?:பார்சல்|ஆர்டர்|பொருள்|பேக்கேஜ்|சாமான்)\s+(?:\S+\s+){0,2}எங்கே",
        ),
    ),
    (
        "when_arrive",
        _rx(
            rf"{_B}when\s+(?:will|would|can|could|should|is|does)\s+(?:it|my|the|this|i|you|they|he)\b[^.?!]{{0,25}}(?:come|arrive|deliver\w*|reach|get|receive|here|show)",
            rf"{_B}when\s+(?:will|is)\s+(?:it|my\s+\w+)\s+(?:be\s+)?(?:here|coming|delivered|due)",
            rf"{_B}(?:what(?:'s|\s+is)\s+the\s+)?(?:eta|expected\s+(?:date|delivery)|delivery\s+date)",
            rf"{_B}by\s+when\b|{_B}how\s+(?:long|soon)\s+(?:will|until|before|for|does|should)|{_B}when\s+(?:can|should|do)\s+i\s+(?:expect|get|receive)",
            rf"{_B}kab\s+(?:tak\s+)?(?:(?:mil|pahunch|aa|a)\s*(?:jayega|jaayega|jaega|jayegi|jaegi)|aayega|aaega|aayegi|milega|milegi|pahunchega|pahunchegi|delivery|ayega|ayegi|aaoge|aaogi|deliver)",
            r"कब\s+(?:तक\s+)?(?:आएगा|आएगी|मिलेगा|मिलेगी|पहुँचेगा|पहुंचेगा|डिलीवरी|आओगे)",
            r"எப்போது\s+(?:\S+\s+){0,2}(?:வரும்|கிடைக்கும்|சேரும்|டெலிவரி|வருவீர்கள்|வருவார்கள்)",
        ),
    ),
]
_QUESTION_RULES = {name: f"Q-{name.upper().replace('_', '-')}-01" for name, _ in _QUESTIONS}


def detect_info_question(text: str) -> tuple[InfoQ, str]:
    """Which question about the order the customer is asking, if any, and the rule that said so."""
    flat = normalize(text).lower()
    for name, rx in _QUESTIONS:
        if rx.search(flat):
            return name, _QUESTION_RULES[name]
    return "none", "Q-NONE-01"


_DISPUTE = _rx(
    # "I was home", "I was there", "I was waiting"
    rf"{_B}i\s+(?:was|were|am)\s+(?:at\s+|in\s+|right\s+)?(?:home|house|there|available|waiting|present|inside)",
    rf"{_B}i\s+was\s+(?:home|at\s+home)\s+(?:only|all\s+day|the\s+whole)",
    rf"{_B}(?:nobody|no\s*one|no\s+body|none|nahi\s+koi)\s+(?:came|come|called|rang|visited|knocked|tried|attempted|reached|contacted|phoned)",
    rf"{_B}no\s+(?:call|calls|visit|attempt|one\s+came|one\s+called)(?:\s+(?:came|received|was\s+made|from\s+you|from\s+anyone))?",
    rf"{_B}(?:i\s+)?(?:did\s*n[o']?t|did\s+not|never|haven'?t|have\s+not)\s+(?:get|got|receive|received|see|saw|hear|heard)\s+(?:any\s+|a\s+)?(?:call|visit|phone|message|courier|attempt|knock)",
    rf"{_B}you\s+(?:never|didn'?t|did\s+not)\s+(?:came|come|called|call|tried|try|visit|attempt|reach|knock)",
    rf"{_B}(?:i\s+)?(?:never|didn'?t|did\s+not|haven'?t)\s+(?:ever\s+)?(?:refus\w*|reject\w*|decline\w*|say\s+no|said\s+no|turn\w*\s+(?:it\s+)?down)",
    rf"{_B}(?:no\s+one|nobody)\s+(?:was\s+)?(?:at|in)\s+(?:the\s+)?(?:door|home|house)",
    rf"{_B}(?:maine|mene|main|humne|hamne)\s+(?:kabhi\s+|koi\s+)?(?:mana|inkaar|refuse|reject)\s+(?:nahi|nhi|nahin|nai)",
    rf"{_B}(?:mana|inkaar|refuse)\s+(?:nahi|nhi|nahin)\s+(?:kiya|kia|kiye)",
    rf"{_B}(?:koi|koi\s+bhi)\s+(?:nahi|nhi|nahin)\s+(?:aaya|aya|aaye|aae|aayi|ayi|aaya\s+tha|bula|call)",
    rf"{_B}(?:koi\s+)?(?:call|phone|fone)\s+(?:nahi|nhi|nahin)\s+(?:aaya|aya|aayi|ayi|kiya|kia|aaye)",
    rf"{_B}(?:main|mai|mein|me)\s+(?:ghar\s+(?:pe|par|mein|me)|home)\s+(?:hi\s+)?(?:tha|thi|the)",
    rf"{_B}ghar\s+(?:pe|par)\s+(?:hi\s+)?(?:tha|thi|the|hoon|hun)",
    r"मैंने\s+(?:कभी\s+)?मना\s+नहीं|(?:कोई|कोई\s+भी)\s+नहीं\s+(?:आया|आए|आई)|(?:कोई\s+)?(?:कॉल|फोन)\s+नहीं\s+(?:आया|आई|किया)",
    r"मैं\s+घर\s+(?:पर|में|पे)\s+(?:ही\s+)?(?:था|थी|थे)|घर\s+(?:पर|पे)\s+ही\s+(?:था|थी)",
    r"நான்\s+வீட்டில்\s+(?:தான்\s+)?இருந்தேன்|யாரும்\s+(?:வரவில்லை|அழைக்கவில்லை|வந்ததில்லை)|(?:அழைப்பு|போன்|கால்)\s+வரவில்லை|நான்\s+மறுக்கவில்லை|மறுக்கவே\s+இல்லை",
)


def detect_dispute(text: str) -> bool:
    """The customer says the recorded attempt did not happen the way it was logged: "I was home", "nobody came",
    "nobody called", "I never refused". We say sorry, say what the courier recorded and offer a new slot."""
    return bool(_DISPUTE.search(normalize(text).lower()))


# ---- a refusal that is denied or asked about is not a refusal ("I never refused it", "who refused it?")

_NEGATED_REFUSAL = _rx(
    rf"{_B}(?:never|not|no\s+one|nobody|didn'?t|did\s+not|haven'?t|have\s+not|hasn'?t|wasn'?t|was\s+not|n'?t)\W+(?:\w+\W+){{0,3}}(?:refus|reject|declin|cancel|return)\w*",
    rf"{_B}(?:refus|reject|declin)\w*\W+(?:\w+\W+){{0,3}}(?:never|not)\b",
    rf"{_B}(?:mana|inkaar|refuse|reject|cancel|return)\s+(?:nahi|nhi|nahin|nai)\s+(?:kiya|kia|kiye|kiyi|kar)",
    r"मना\s+नहीं|इनकार\s+नहीं|रद्द\s+नहीं|कैंसल\s+नहीं|मना\s+नही",
    r"மறுக்கவில்லை|மறுக்கவே\s+இல்லை|ரத்து\s+செய்யவில்லை",
)
_ASKING = _rx(
    r"^\W*(?:who|whom|why|when|where|which|what|how|did|do|does|was|were|is|are|has|have|can|could|kisne|kyun|kyu|kya|kab|kaun|kahan|kaise)\b",
    r"^\W*(?:कौन|किसने|क्यों|क्या|कब|कहाँ|कैसे)",
    r"^\W*(?:யார்|ஏன்|என்ன|எப்போது|எங்கே|எப்படி)",
)


def refusal_is_not_a_claim(clause: str, asked: bool) -> bool:
    """True for a clause that mentions refusing but says the customer did not, or asks who did."""
    flat = clause.strip()
    return (
        bool(_NEGATED_REFUSAL.search(flat))
        or (asked and bool(_ASKING.search(flat)))
        or bool(regex.search(r"(?<![\w])who(?:m)?\s+(?:refus|reject|declin)", flat, regex.I))
    )


# ---- "I want to talk to a person": the one thing every "we do not have that" answer offers

_PERSON = _rx(
    r"^\W*(?:a\s+|the\s+)?(?:person|human|agent|executive|representative|someone|insaan|manager)\W*$",
    rf"{_B}(?:talk|speak|chat|connect|transfer|get\s+me|put\s+me|call\s+me|contact\s+me|reach\s+me)\b[^.?!]{{0,30}}\b(?:person|human|agent|someone|somebody|executive|representative|manager|desk|support|team|staff)",
    rf"{_B}(?:person|human|agent|executive|representative|someone|somebody)\s+(?:to\s+)?(?:call|talk|speak|help|contact|check)",
    rf"{_B}(?:customer\s+(?:care|support|service)|helpline)(?![\w])",
    rf"{_B}(?:kisi|koi)\s+(?:insaan|insan|aadmi|banda|bande|person|executive|agent)\s+(?:se|ko)\s+(?:baat|bat|call|bhejo|milao)",
    rf"{_B}(?:insaan|insan|person|executive|agent|desk)\s+(?:se\s+baat|se\s+bat|chahiye|ko\s+bhejo|ko\s+call)",
    rf"{_B}mujhe\s+(?:kisi\s+se|insaan\s+se|person\s+se)\s+baat",
    r"(?:किसी|कोई)\s+(?:इंसान|व्यक्ति|आदमी|एजेंट|कर्मचारी)\s+(?:से|को)\s+(?:बात|कॉल)|(?:इंसान|व्यक्ति|एजेंट)\s+(?:से\s+बात|चाहिए)",
    r"(?:ஒருவருடன்|ஒரு\s+நபருடன்|மனிதருடன்|எவரிடமாவது|யாரிடமாவது)\s+(?:பேச|பேசவேண்டும்)|(?:நபர்|மனிதர்)\s+(?:வேண்டும்|பேச)",
)


def detect_person_request(text: str) -> bool:
    """The customer asks for a person. Only a clear request: a stray "person" in a sentence is not one."""
    return bool(_PERSON.search(normalize(text).lower()))
