"""What the customer is claiming when the message carries no date: a return or cancellation, "I never
ordered this", or abuse. Local rules, so these work with no model and for ADDRESS_ISSUE cases, where no
customer text ever reaches a model.

A reply that is really about money ("paise wapas karo") or about cash ("I don't want to pay cash") is not
a refusal. Native-script cues need a native speaker's check.
"""

from __future__ import annotations

from typing import Literal

import regex

from app.agent.resolve.questions import refusal_is_not_a_claim
from app.privacy.scripts import normalize

Claim = Literal["none", "refusal", "never_ordered", "abuse", "address_wrong"]

_B = r"(?<![\w])"
_E = r"(?![\w])"


def _rx(*parts: str) -> regex.Pattern[str]:
    return regex.compile("|".join(parts), regex.I)


_NEVER_ORDERED = _rx(
    # English
    rf"{_B}(?:never|didn'?t|did\s+not|haven'?t|have\s+not|hadn'?t)\s+(?:ever\s+)?(?:order(?:ed)?|place[d]?|ask(?:ed)?\s+for|buy|bought)",
    rf"{_B}not\s+(?:my|our|mine|ordered\s+by\s+me)(?:\s+order)?{_E}",
    rf"{_B}no\s+one\s+(?:here\s+)?ordered{_E}",
    # Hinglish: maine order hi nahi kiya / maine kabhi order nahi diya / maine nahi mangaya
    rf"{_B}(?:maine|maene|mene|humne|hamne)\b[^.,;!?\n]{{0,25}}\border\b[^.,;!?\n]{{0,15}}\b(?:nahi|nhi|nahin|nai)\b",
    rf"{_B}(?:maine|maene|mene|humne|hamne)\b[^.,;!?\n]{{0,20}}\b(?:nahi|nhi|nahin)\s+(?:manga|mangaya|mangwaya|mangwai)",
    rf"{_B}order\s+(?:hi\s+)?(?:nahi|nhi|nahin)\s+(?:kiya|diya|manga)",
    # Hindi
    r"(?:मैंने|मैने|हमने)[^।.,;!?\n]{0,25}(?:ऑर्डर|आर्डर|ऑडर|ऑर्डर)[^।.,;!?\n]{0,15}नहीं",
    r"(?:मैंने|मैने|हमने)[^।.,;!?\n]{0,20}नहीं\s+(?:मंगाया|मँगाया|मंगवाया)",
    r"(?:ऑर्डर|आर्डर)\s+(?:ही\s+)?नहीं\s+(?:किया|दिया)",
    # Tamil: நான் இதை ஆர்டர் செய்யவில்லை
    r"ஆர்டர்[^.,;!?\n]{0,15}(?:செய்ய|பண்ண)(?:வில்லை|வே\s*இல்லை|ல)",
    # Telugu, Kannada
    r"ఆర్డర్[^.,;!?\n]{0,15}చేయలేదు",
    r"ಆರ್ಡರ್[^.,;!?\n]{0,15}ಮಾಡಿಲ್ಲ",
)

_REFUSAL = _rx(
    # English: "don't want it", "cancel", "return it", "send it back"
    rf"{_B}(?:do\s*not|don'?t|dont|no\s+longer)\s+(?:want|need)\s+(?:it|this|that|the\s+(?:parcel|order|item|product|package)|these)(?:\s+any\s*more)?{_E}",
    rf"{_B}(?:do\s*not|don'?t|dont)\s+(?:want|need)\s+(?:it\s+)?any\s*more{_E}",
    rf"{_B}no\s+longer\s+(?:want|need|interested){_E}",
    rf"{_B}(?:not\s+interested|changed\s+my\s+mind|refus(?:e|ed|ing)){_E}",
    rf"{_B}cancel(?:led|ling)?{_E}",
    rf"{_B}(?:please\s+)?return\s+(?:it|this|that|the\s+(?:parcel|order|item|product|package)|my\s+(?:order|parcel)|to\s+(?:the\s+)?(?:seller|sender|warehouse))",
    r"^\s*(?:please\s+)?return[\s.!]*$",
    rf"{_B}(?:send|take|ship)\s+(?:it|this|that|the\s+\w+)\s+back{_E}",
    rf"{_B}go\s+back\s+to\s+(?:the\s+)?(?:seller|sender){_E}",
    rf"{_B}(?:rto|return\s+to\s+origin){_E}",
    # Hinglish
    rf"{_B}(?:ab\s+)?(?:nahi|nhi|nahin)\s+chahiye(?:\s+(?:ab|mujhe|yeh|ye|ise))?{_E}",
    rf"{_B}(?:mujhe\s+)?(?:yeh|ye|ise)\s+(?:nahi|nhi)\s+chahiye{_E}",
    rf"{_B}wapas\s+(?:le\s*(?:jao|jaao|jaiye|jao\s*ji)|bhej\s*(?:do|dena|dijiye|o)|kar\s*do\s+(?:order|parcel)){_E}",
    rf"{_B}(?:le\s*jao|lejao|le\s*jaiye)(?:\s+wapas)?{_E}",
    rf"{_B}(?:order\s+)?cancel\s+(?:karo|kar\s*do|kardo|kijiye|kijie|kro){_E}",
    rf"{_B}return\s+(?:karo|kar\s*do|kardo|kijiye|kro){_E}",
    rf"{_B}(?:order|parcel)\s+(?:wapas|return|cancel)(?:\s+(?:karo|kar\s*do|kijiye))?{_E}",
    rf"{_B}lena\s+nahi\s+hai{_E}",
    # Hindi
    r"नहीं\s+चाहिए|नही\s+चाहिए",
    r"वापस\s+(?:ले\s+)?(?:जाइए|जाओ|जाइये|भेज\w*|कर\s*दो)",
    r"रद्द|कैंसल|कैन्सल|लौटा\w*|मना\s+कर",
    # Tamil
    r"வேண்டாம்|ரத்து|திருப்பி\s*அனுப்ப\w*|திரும்ப\s*அனுப்ப\w*|விரும்பவில்லை|வாங்க\s*மாட்டேன்",
    # Telugu, Kannada
    r"వద్దు|రద్దు|తిరిగి\s*పంపండి|వాపస్|ఇష్టం\s*లేదు",
    r"ಬೇಡ|ರದ್ದು|ವಾಪಸ್|ಹಿಂತಿರುಗಿಸ\w*",
)
# money or cash talk: "paise wapas karo", "I don't want to pay cash", "नहीं चाहिए छूट" are not a refusal
_ADDRESS_WRONG = _rx(
    # English
    rf"{_B}address\s+(?:is\s+|was\s+|seems\s+)?(?:wrong|incorrect|not\s+(?:correct|right)|different|changed|has\s+changed|mistake)",
    rf"{_B}(?:wrong|incorrect)\s+address",
    rf"{_B}(?:change|update|correct|fix|edit)\s+(?:my\s+|the\s+|our\s+)?address",
    rf"{_B}(?:new|different|another)\s+address",
    rf"{_B}(?:moved|shifted)\s+(?:to\s+)?(?:a\s+)?(?:new|another)",
    # Hinglish
    rf"{_B}address\s+(?:galat|ghalat|sahi\s+nahi|badal\w*|change|badla|alag)",
    rf"{_B}(?:galat|ghalat)\s+address",
    rf"{_B}(?:naya|nayi)\s+address",
    rf"{_B}pata\s+(?:galat|badal\w*)",
    # Hindi
    r"(?:पता|एड्रेस|अड्रेस|ऐड्रेस)\s+(?:गलत|ग़लत|बदल\w*|सही\s+नहीं|ठीक\s+नहीं|अलग)",
    r"(?:गलत|ग़लत)\s+(?:पता|एड्रेस)|नया\s+(?:पता|एड्रेस)",
    # Tamil
    r"முகவரி\w*\s*(?:தவறு|தவறாக|தவறானது|சரியில்லை|சரி\s*இல்லை|மாற்ற\w*|மாறி\w*|வேறு)",
    r"தவறான\s+முகவரி|புதிய\s+முகவரி",
    # Telugu, Kannada
    r"చిరునామా\s*(?:తప్పు|మార్చ\w*)|ವಿಳಾಸ\s*(?:ತಪ್ಪು|ಬದಲ\w*)",
)
_MONEY = _rx(
    rf"{_B}(?:paise|paisa|rupay\w*|money|refund|amount|payment|cash|discount|coupon|cashback|charge\w*|fees?)(?![\w])",
    r"पैसे|पैसा|रुपये|रिफंड|भुगतान|कैश|छूट|डिस्काउंट|பணம்|ரீஃபண்ட்|கேஷ்|தள்ளுபடி|డబ్బు|ಹಣ",
)

_ABUSE = _rx(
    rf"{_B}(?:idiots?|stupid|useless|bastards?|scum\w*|assholes?|bitch\w*|moron\w*|crooks?|scammers?|thieves)(?![\w])",
    rf"{_B}(?:f+u+c+k\w*|f\*+k\w*|shit\w*|bullshit|damn\s+you|go\s+to\s+hell|shut\s+up|screw\s+you)(?![\w])",
    rf"{_B}worst\s+(?:company|service|people|delivery)(?![\w])",
    rf"{_B}wasting\s+(?:my|our)\s+time(?![\w])",
    # Hinglish
    rf"{_B}(?:pagal|bewakoof|bevkoof|bakwas|chutiy\w*|harami\w*|kamin[ae]\w*|gadha|ullu|bhosd\w*|madarchod|behenchod|saala|sala|gandu)(?![\w])",
    rf"{_B}(?:bekaar|bekar)\s+(?:ho|hai|log|company|service)(?![\w])",
    rf"{_B}(?:tum|aap)\s+(?:log\s+)?(?:bekaar|bekar)(?![\w])",
    rf"{_B}(?:dimaag|dimag)\s+mat\s+(?:khao|khaao)(?![\w])",
    rf"{_B}(?:pareshan|tang)\s+mat\s+(?:karo|karna|kijiye)(?![\w])",
    rf"{_B}baar\s+baar\s+(?:message|msg|call)\s+kyun(?![\w])",
    # Hindi
    r"बेवकूफ|पागल|घटिया|कमीने?|हरामी|चुतिया|गधा|उल्लू|भाड़\s+में\s+जाओ",
    r"(?:तुम|आप)\s+(?:लोग\s+)?बेकार|बेकार\s+(?:हो|कंपनी|सर्विस)",
    r"परेशान\s+मत\s+करो|दिमाग\s+मत\s+खाओ|तंग\s+मत\s+करो",
    # Tamil
    r"முட்டாள்\w*|பயனற்ற\w*|கேவலம்|நாயே|கழுதை|சனியன்|(?:தொல்லை|தொந்தரவு)\s+செய்யாதீ\w*",
    # Telugu, Kannada
    r"వెధవ\w*|పిచ్చి\w*|పనికిరాని\w*|ಮೂರ್ಖ\w*|ಹುಚ್ಚ\w*",
)


def detect_claim(text: str) -> tuple[Claim, str]:
    """(claim, rule id). Abuse wins over the rest (the case ends politely), then "never ordered", then a
    refusal, then "my address is wrong". "none" when the message claims none of these."""
    flat = normalize(text).lower()
    if _ABUSE.search(flat):
        return "abuse", "CLAIM-ABUSE-01"
    if _NEVER_ORDERED.search(flat):
        return "never_ordered", "CLAIM-NEVER-01"
    for clause, end in regex.findall(r"([^,.;!?।\n]+)([,.;!?।\n]*)", flat):
        if (
            _REFUSAL.search(clause)
            and not _MONEY.search(clause)
            and not refusal_is_not_a_claim(clause, "?" in end)  # "I never refused it", "who refused it?"
        ):
            return "refusal", "CLAIM-REFUSAL-01"
    if _ADDRESS_WRONG.search(flat):
        return "address_wrong", "CLAIM-ADDRESS-01"
    return "none", "CLAIM-NONE-01"


_CONCESSION = _rx(
    rf"{_B}(?:refunds?|money\s+back|(?:get|want)\s+my\s+money|discounts?|coupons?|cashback|compensat\w*|waive\w*)(?![\w])",
    rf"{_B}free\s+(?:delivery|shipping|of\s+charge)(?![\w])",
    rf"{_B}(?:delivery|shipping)\s+(?:charges?|fees?)\s+(?:waive|free|remove|maaf|kam)\w*",
    rf"{_B}(?:reduce|lower|less|kam)\s+(?:the\s+)?(?:price|amount|cost|rate)(?![\w])",
    rf"{_B}(?:paise|paisa|rupay\w*)\s+wapas(?![\w])",
    rf"{_B}(?:discount|chhoot|chhut|muft|refund)(?![\w])",
    r"रिफंड|रीफंड|डिस्काउंट|छूट|मुफ़्त|मुफ्त|फ्री\s+डिलीवरी|(?:पैसे|पैसा|रुपये)\s+वापस|चार्ज\s+माफ़?",
    r"ரீஃபண்ட்|ரிபண்ட்|ரீபண்ட்|தள்ளுபடி|இலவச\w*|பணம்\s+திரும்ப",
    r"రిఫండ్|డిస్కౌంట్|ఉచిత\w*|ರಿಫಂಡ್|ಡಿಸ್ಕೌಂಟ್|ಉಚಿತ\w*",
)


_REFUND = _rx(
    rf"{_B}(?:refunds?|money\s+back|(?:get|want)\s+my\s+money|(?:paise|paisa|rupay\w*)\s+wapas)(?![\w])",
    r"रिफंड|रीफंड|(?:पैसे|पैसा|रुपये)\s+वापस|ரீஃபண்ட்|ரிபண்ட்|ரீபண்ட்|பணம்\s+திரும்ப|రిఫండ్|ರಿಫಂಡ್",
)


def detect_refund_ask(text: str) -> bool:
    """The concession is money back (not a discount or free delivery): we decline it and never answer
    it by offering a return, because "money back" and "take it back" are different requests."""
    return bool(_REFUND.search(normalize(text).lower()))


def detect_concession(text: str) -> bool:
    """A request for a refund, discount or free delivery. We never promise one: the reply says so."""
    return bool(_CONCESSION.search(normalize(text).lower()))
