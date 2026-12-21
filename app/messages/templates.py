"""Fixed sentences per language: the whole reply path while no model is connected.

English, Hinglish, Hindi and Tamil are written; Telugu and Kannada fall back to English until a
native speaker supplies them. Every Hindi and Tamil sentence needs a native speaker's check.
Placeholders are filled by code: {brand} {item} {amount} {date} {slot}. Nothing here promises a
refund, a discount or free delivery, and a test enforces that.
"""

from __future__ import annotations

from datetime import date
from typing import Final

from app.privacy.scripts import Lang

LANGS: Final = ("en", "hinglish", "hi", "ta")
_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

SLOT_WORDS: Final[dict[str, dict[str, str]]] = {
    "en": {"morning": "morning", "afternoon": "afternoon", "evening": "evening"},
    "hinglish": {"morning": "subah", "afternoon": "dopahar", "evening": "shaam"},
    "hi": {"morning": "सुबह", "afternoon": "दोपहर", "evening": "शाम"},
    "ta": {"morning": "காலை", "afternoon": "மதியம்", "evening": "மாலை"},
}

T: Final[dict[str, dict[str, str]]] = {
    "open_reach": {
        "en": "Hi! This is {brand}'s delivery team. We could not deliver your {item} (amount due ₹{amount}) because we could not reach you. When should we try again? We can deliver from today up to 3 days ahead (not on Sundays), in the morning, afternoon or evening.",
        "hinglish": "Namaste! Main {brand} ki delivery team se hoon. Aapka {item} (baaki rakam ₹{amount}) deliver nahi ho paya kyunki aap tak pahunch nahi paaye. Dobara kab try karein? Hum aaj se 3 din tak (Sunday chhodkar) subah, dopahar ya shaam ko deliver kar sakte hain.",
        "hi": "नमस्ते! मैं {brand} की डिलीवरी टीम से बोल रहा हूँ। आपका {item} (बकाया राशि ₹{amount}) डिलीवर नहीं हो सका क्योंकि हम आप तक पहुँच नहीं पाए। दोबारा कब कोशिश करें? हम आज से 3 दिन तक (रविवार छोड़कर) सुबह, दोपहर या शाम को डिलीवर कर सकते हैं।",
        "ta": "வணக்கம்! நான் {brand} டெலிவரி குழுவிலிருந்து பேசுகிறேன். உங்கள் {item} (செலுத்த வேண்டிய தொகை ₹{amount}) உங்களை தொடர்பு கொள்ள முடியாததால் டெலிவரி செய்ய முடியவில்லை. மீண்டும் எப்போது முயற்சிக்கலாம்? இன்று முதல் 3 நாட்களுக்குள் (ஞாயிறு தவிர) காலை, மதியம் அல்லது மாலை டெலிவரி செய்யலாம்.",
    },
    "open_future": {
        "en": "Hi! This is {brand}'s delivery team about your {item} (amount due ₹{amount}). You asked for a later delivery. Which day and time slot suits you? We can deliver from today up to 3 days ahead (not on Sundays), in the morning, afternoon or evening.",
        "hinglish": "Namaste! Main {brand} ki delivery team se hoon, aapke {item} (baaki rakam ₹{amount}) ke baare mein. Aapne baad mein delivery maangi thi. Kaunsa din aur slot theek rahega? Hum aaj se 3 din tak (Sunday chhodkar) subah, dopahar ya shaam ko deliver kar sakte hain.",
        "hi": "नमस्ते! मैं {brand} की डिलीवरी टीम से बोल रहा हूँ, आपके {item} (बकाया राशि ₹{amount}) के बारे में। आपने बाद में डिलीवरी मांगी थी। कौन सा दिन और समय ठीक रहेगा? हम आज से 3 दिन तक (रविवार छोड़कर) सुबह, दोपहर या शाम को डिलीवर कर सकते हैं।",
        "ta": "வணக்கம்! நான் {brand} டெலிவரி குழுவிலிருந்து பேசுகிறேன், உங்கள் {item} (செலுத்த வேண்டிய தொகை ₹{amount}) பற்றி. நீங்கள் பிறகு டெலிவரி கேட்டிருந்தீர்கள். எந்த நாள், எந்த நேரம் வசதியாக இருக்கும்? இன்று முதல் 3 நாட்களுக்குள் (ஞாயிறு தவிர) காலை, மதியம் அல்லது மாலை டெலிவரி செய்யலாம்.",
    },
    "open_other": {
        "en": "Hi! This is {brand}'s delivery team. We could not deliver your {item} (amount due ₹{amount}). Please tell us how we can help.",
        "hinglish": "Namaste! Main {brand} ki delivery team se hoon. Aapka {item} (baaki rakam ₹{amount}) deliver nahi ho paya. Bataiye hum kaise madad kar sakte hain.",
        "hi": "नमस्ते! मैं {brand} की डिलीवरी टीम से बोल रहा हूँ। आपका {item} (बकाया राशि ₹{amount}) डिलीवर नहीं हो सका। कृपया बताइए हम कैसे मदद कर सकते हैं।",
        "ta": "வணக்கம்! நான் {brand} டெலிவரி குழுவிலிருந்து பேசுகிறேன். உங்கள் {item} (செலுத்த வேண்டிய தொகை ₹{amount}) டெலிவரி செய்ய முடியவில்லை. நாங்கள் எப்படி உதவலாம் என்று சொல்லுங்கள்.",
    },
    "ask_when": {
        "en": "Which day and time slot would you like? We can deliver from today up to 3 days ahead (not on Sundays), in the morning, afternoon or evening.",
        "hinglish": "Kaunsa din aur slot chahiye? Hum aaj se 3 din tak (Sunday chhodkar) subah, dopahar ya shaam ko deliver kar sakte hain.",
        "hi": "कौन सा दिन और समय चाहिए? हम आज से 3 दिन तक (रविवार छोड़कर) सुबह, दोपहर या शाम को डिलीवर कर सकते हैं।",
        "ta": "எந்த நாள், எந்த நேரம் வேண்டும்? இன்று முதல் 3 நாட்களுக்குள் (ஞாயிறு தவிர) காலை, மதியம் அல்லது மாலை டெலிவரி செய்யலாம்.",
    },
    "ask_day": {
        "en": "Which day would you like? We can deliver from today up to 3 days ahead, except Sundays.",
        "hinglish": "Kaunsa din chahiye? Hum aaj se 3 din tak deliver kar sakte hain, Sunday ko chhodkar.",
        "hi": "कौन सा दिन चाहिए? हम आज से 3 दिन तक डिलीवर कर सकते हैं, रविवार को छोड़कर।",
        "ta": "எந்த நாள் வேண்டும்? இன்று முதல் 3 நாட்களுக்குள் டெலிவரி செய்யலாம், ஞாயிறு தவிர.",
    },
    "ask_slot": {
        "en": "Which time slot works: morning, afternoon or evening?",
        "hinglish": "Kaunsa slot theek rahega: subah, dopahar ya shaam?",
        "hi": "कौन सा समय ठीक रहेगा: सुबह, दोपहर या शाम?",
        "ta": "எந்த நேரம் வசதி: காலை, மதியம் அல்லது மாலை?",
    },
    "confirm": {
        "en": "Shall I book the re-attempt for {date}, {slot}? Reply YES to confirm.",
        "hinglish": "Kya main {date}, {slot} ke liye dobara delivery book kar doon? Confirm karne ke liye YES likhiye.",
        "hi": "क्या मैं {date}, {slot} के लिए दोबारा डिलीवरी बुक कर दूँ? पक्का करने के लिए YES लिखिए।",
        "ta": "{date}, {slot} க்கு மீண்டும் டெலிவரி பதிவு செய்யட்டுமா? உறுதிப்படுத்த YES என்று அனுப்புங்கள்.",
    },
    "done": {
        "en": "Done. Your delivery is booked for {date}, {slot}.",
        "hinglish": "Ho gaya. Aapki delivery {date}, {slot} ke liye book ho gayi hai.",
        "hi": "हो गया। आपकी डिलीवरी {date}, {slot} के लिए बुक हो गई है।",
        "ta": "முடிந்தது. உங்கள் டெலிவரி {date}, {slot} க்கு பதிவு செய்யப்பட்டுள்ளது.",
    },
    "invalid_date": {
        "en": "Sorry, we can only re-attempt from today up to 3 days ahead, and not on Sundays. Which day would you like?",
        "hinglish": "Maaf kijiye, hum sirf aaj se 3 din tak delivery kar sakte hain, Sunday ko nahi. Kaunsa din theek rahega?",
        "hi": "माफ़ कीजिए, हम सिर्फ़ आज से 3 दिन तक डिलीवरी कर सकते हैं, रविवार को नहीं। कौन सा दिन ठीक रहेगा?",
        "ta": "மன்னிக்கவும், இன்று முதல் 3 நாட்களுக்குள் மட்டுமே டெலிவரி செய்ய முடியும், ஞாயிறு அல்ல. எந்த நாள் வசதி?",
    },
    "clarify": {
        "en": "Sorry, I did not understand. Which day and time slot (morning, afternoon or evening) would you like?",
        "hinglish": "Maaf kijiye, main samajh nahi paya. Kaunsa din aur slot (subah, dopahar ya shaam) chahiye?",
        "hi": "माफ़ कीजिए, मैं समझ नहीं पाया। कौन सा दिन और समय (सुबह, दोपहर या शाम) चाहिए?",
        "ta": "மன்னிக்கவும், எனக்கு புரியவில்லை. எந்த நாள், எந்த நேரம் (காலை, மதியம் அல்லது மாலை) வேண்டும்?",
    },
    "handoff": {
        "en": "Thank you. Our NDR team will contact you shortly.",
        "hinglish": "Dhanyavaad. Hamari NDR team jaldi aapse sampark karegi.",
        "hi": "धन्यवाद। हमारी NDR टीम जल्द ही आपसे संपर्क करेगी।",
        "ta": "நன்றி. எங்கள் NDR குழு விரைவில் உங்களை தொடர்பு கொள்ளும்.",
    },
    "handoff_change": {
        "en": "I cannot change this booking automatically. Our NDR team will contact you shortly to help.",
        "hinglish": "Main yeh booking apne aap nahi badal sakta. Hamari NDR team jaldi aapse sampark karegi.",
        "hi": "मैं यह बुकिंग अपने आप नहीं बदल सकता। हमारी NDR टीम जल्द ही आपसे संपर्क करेगी।",
        "ta": "இந்த பதிவை என்னால் தானாக மாற்ற முடியாது. எங்கள் NDR குழு விரைவில் உங்களை தொடர்பு கொள்ளும்.",
    },
    "stop_ack": {
        "en": "Understood. We have stopped messaging you. Thank you.",
        "hinglish": "Samajh gaye. Humne aapko message bhejna band kar diya hai. Dhanyavaad.",
        "hi": "समझ गए। हमने आपको संदेश भेजना बंद कर दिया है। धन्यवाद।",
        "ta": "புரிந்தது. உங்களுக்கு செய்திகள் அனுப்புவதை நிறுத்திவிட்டோம். நன்றி.",
    },
    "checking": {
        "en": "I am checking this with our delivery system. Our team will confirm shortly.",
        "hinglish": "Main yeh hamare delivery system mein check kar raha hoon. Hamari team jaldi confirm karegi.",
        "hi": "मैं इसे हमारे डिलीवरी सिस्टम में जाँच रहा हूँ। हमारी टीम जल्द ही पुष्टि करेगी।",
        "ta": "இதை எங்கள் டெலிவரி அமைப்பில் சரிபார்க்கிறேன். எங்கள் குழு விரைவில் உறுதிப்படுத்தும்.",
    },
}


# Every opening ends with how to stop. The keyword is the English word STOP in every language, so
# the opt-out never depends on a native-language phrase we have not had checked.
STOP_HINT: Final[dict[str, str]] = {
    "en": "Reply STOP to opt out.",
    "hinglish": "Opt out karne ke liye STOP likhiye.",
    "hi": "संदेश बंद करने के लिए STOP लिखें।",
    "ta": "நிறுத்த STOP என்று அனுப்புங்கள்.",
}


def fmt_date(d: date) -> str:
    """Language-neutral and unambiguous: "Tue 22 Dec"."""
    return f"{_DAYS[d.weekday()]} {d.day} {_MONTHS[d.month - 1]}"


def render(key: str, lang: Lang | None, **fields: str) -> str:
    """The sentence for `lang`. Telugu and Kannada use English for now; an unknown language opens
    in English and Hinglish together, as CLAUDE.md asks, and later turns mirror the customer."""
    if lang is None or lang == "unknown":
        return render(key, "en", **fields) + "\n\n" + render(key, "hinglish", **fields)
    chosen = lang if lang in LANGS else "en"
    if "slot" in fields and fields["slot"] in SLOT_WORDS["en"]:
        fields = {**fields, "slot": SLOT_WORDS[chosen][fields["slot"]]}
    text = T[key][chosen].format(**fields)
    return f"{text} {STOP_HINT[chosen]}" if key.startswith("open_") else text
