"""What the phone says: fixed sentences per language, each under 20 words, and the TwiML that carries them.

Only the brand and "your delivery" are named. Never the customer's name, an address, the item or an amount: someone
else may pick up. The words are written by us (no model on the phone line) and need a native speaker's review.
Telugu and Kannada fall back to English, as in chat.
"""

# ruff: noqa: E501
from __future__ import annotations

import re
from datetime import date
from xml.sax.saxutils import escape

from app.privacy.scripts import Lang

PhoneLang = str  # en, hinglish, hi, ta

# Twilio voice and the language its speech recognition should listen for.
VOICE: dict[str, tuple[str, str]] = {  # lang -> (<Say> attributes, Gather language)
    "en": ('language="en-IN"', "en-IN"),
    "hinglish": ('language="en-IN"', "hi-IN"),
    "hi": ('voice="Google.hi-IN-Standard-A" language="hi-IN"', "hi-IN"),
    "ta": ('voice="Google.ta-IN-Standard-A" language="ta-IN"', "ta-IN"),
}

SLOT: dict[str, dict[str, str]] = {
    "en": {"morning": "morning", "afternoon": "afternoon", "evening": "evening"},
    "hinglish": {"morning": "subah", "afternoon": "dopahar", "evening": "shaam"},
    "hi": {"morning": "सुबह", "afternoon": "दोपहर", "evening": "शाम"},
    "ta": {"morning": "காலை", "afternoon": "மதியம்", "evening": "மாலை"},
}
WEEKDAY: dict[str, tuple[str, ...]] = {
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
    "hinglish": ("Somvaar", "Mangalvaar", "Budhvaar", "Guruvaar", "Shukravaar", "Shanivaar", "Ravivaar"),
    "hi": ("सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"),
    "ta": ("திங்கள்", "செவ்வாய்", "புதன்", "வியாழன்", "வெள்ளி", "சனி", "ஞாயிறு"),
}
RELATIVE: dict[str, tuple[str, str]] = {  # today, tomorrow
    "en": ("today", "tomorrow"),
    "hinglish": ("aaj", "kal"),
    "hi": ("आज", "कल"),
    "ta": ("இன்று", "நாளை"),
}

TEXT: dict[str, dict[str, str]] = {
    "en": {
        "hello": "This is an automated assistant about your {brand} delivery.",
        "menu": "Press 1 for morning, 2 for afternoon, 3 for evening, 0 for a person, 9 to stop calls.",
        "unclear": "Sorry, I did not catch that.",
        "unavailable": "Sorry, that time is not available.",
        "booked": "Done. Your delivery is booked for {day}, {slot}. Goodbye.",
        "stopped": "Understood. We will not contact you again. Goodbye.",
        "person": "A person from the delivery desk will contact you. Goodbye.",
        "link": "I have sent a link to your chat to type the address. Goodbye.",
        "nolink": "A person from the delivery desk will help with that. Goodbye.",
        "none": "Sorry, I could not hear you. The delivery desk will contact you. Goodbye.",
        "chat_link": "Please type your address here: {link}",
        "ask": "You can just tell me when you would like it, or press a key.",
        "when": "Which day and time would you like?",
        "st_hello": "Hello!",
        "st_who": "I am an automated assistant for {brand}, calling about your delivery.",
        "st_bot": "Yes, I am an automated assistant. Press 0 any time for a person.",
        "st_scam": "This is a real call about your delivery. Press 0 to speak to a person.",
        "apology": "Sorry about that.",
        "no_concession": "Sorry, I cannot arrange that on this call.",
        "why_nr": "The courier could not reach you.",
        "why_addr": "The courier could not find the address.",
        "why_cod": "The payment was not ready at the door.",
        "why_ref": "The parcel was not accepted at the door.",
        "why_fut": "A later delivery date was asked for.",
        "paid": "I cannot see payments on this call. The delivery desk can check it.",
        "readback": "I heard {day}, {slot}. Say yes, or press 1 to confirm. Press 2 to choose again.",
    },
    "hinglish": {
        "hello": "Namaste, yeh aapki {brand} delivery ke baare mein ek automated assistant hai.",
        "menu": "Subah ke liye 1, dopahar 2, shaam 3 dabayein. Insaan ke liye 0. Call band karne ke liye 9.",
        "unclear": "Maaf kijiye, samajh nahin aaya.",
        "unavailable": "Maaf kijiye, yeh samay available nahin hai.",
        "booked": "Ho gaya. Aapki delivery {day}, {slot} ke liye book ho gayi hai. Dhanyavaad.",
        "stopped": "Theek hai. Hum aapko dobara sampark nahin karenge. Dhanyavaad.",
        "person": "Delivery desk se koi aapse sampark karega. Dhanyavaad.",
        "link": "Maine address likhne ke liye aapki chat mein link bhej diya hai. Dhanyavaad.",
        "nolink": "Delivery desk se koi isme madad karega. Dhanyavaad.",
        "none": "Maaf kijiye, aawaz nahin aayi. Delivery desk aapse sampark karega. Dhanyavaad.",
        "chat_link": "Kripya apna address yahan likhein: {link}",
        "ask": "Aap bas bata dijiye kab chahiye, ya koi key dabayein.",
        "when": "Aapko kaunsa din aur samay chahiye?",
        "st_hello": "Namaste!",
        "st_who": "Main {brand} ka automated assistant hoon, aapki delivery ke baare mein call kar raha hoon.",
        "st_bot": "Haan, main ek automated assistant hoon. Insaan ke liye kabhi bhi 0 dabayein.",
        "st_scam": "Yeh aapki delivery ke baare mein asli call hai. Insaan se baat ke liye 0 dabayein.",
        "apology": "Iske liye maaf kijiye.",
        "no_concession": "Maaf kijiye, main yeh is call par nahin kar sakta.",
        "why_nr": "Courier aap tak pahunch nahin paya.",
        "why_addr": "Courier ko address nahin mila.",
        "why_cod": "Darwaze par payment taiyar nahin tha.",
        "why_ref": "Parcel darwaze par liya nahin gaya.",
        "why_fut": "Baad ki delivery date maangi gayi thi.",
        "paid": "Main is call par payment nahin dekh sakta. Delivery desk check kar sakta hai.",
        "readback": "Maine {day}, {slot} suna. Haan bolein ya pakka karne ke liye 1 dabayein. Dobara chunne ke liye 2.",
    },
    "hi": {
        "hello": "नमस्ते, यह आपकी {brand} डिलीवरी के बारे में एक स्वचालित सहायक है।",
        "menu": "सुबह के लिए 1, दोपहर 2, शाम 3 दबाएं। व्यक्ति के लिए 0। कॉल बंद करने के लिए 9।",
        "unclear": "क्षमा करें, समझ नहीं आया।",
        "unavailable": "क्षमा करें, यह समय उपलब्ध नहीं है।",
        "booked": "हो गया। आपकी डिलीवरी {day}, {slot} के लिए बुक हो गई है। धन्यवाद।",
        "stopped": "ठीक है। हम आपसे दोबारा संपर्क नहीं करेंगे। धन्यवाद।",
        "person": "डिलीवरी डेस्क से कोई आपसे संपर्क करेगा। धन्यवाद।",
        "link": "मैंने पता लिखने के लिए आपकी चैट में लिंक भेज दिया है। धन्यवाद।",
        "nolink": "डिलीवरी डेस्क से कोई इसमें मदद करेगा। धन्यवाद।",
        "none": "क्षमा करें, आवाज़ नहीं आई। डिलीवरी डेस्क आपसे संपर्क करेगा। धन्यवाद।",
        "chat_link": "कृपया अपना पता यहाँ लिखें: {link}",
        "ask": "आप बस बता दीजिए कि कब चाहिए, या कोई बटन दबाएं।",
        "when": "आपको कौन सा दिन और समय चाहिए?",
        "st_hello": "नमस्ते!",
        "st_who": "मैं {brand} का स्वचालित सहायक हूँ, आपकी डिलीवरी के बारे में कॉल कर रहा हूँ।",
        "st_bot": "हाँ, मैं एक स्वचालित सहायक हूँ। व्यक्ति से बात के लिए कभी भी 0 दबाएं।",
        "st_scam": "यह आपकी डिलीवरी के बारे में असली कॉल है। व्यक्ति से बात के लिए 0 दबाएं।",
        "apology": "इसके लिए क्षमा करें।",
        "no_concession": "क्षमा करें, मैं यह इस कॉल पर नहीं कर सकता।",
        "why_nr": "कूरियर आप तक नहीं पहुँच सका।",
        "why_addr": "कूरियर को पता नहीं मिला।",
        "why_cod": "दरवाज़े पर भुगतान तैयार नहीं था।",
        "why_ref": "पार्सल दरवाज़े पर नहीं लिया गया।",
        "why_fut": "बाद की डिलीवरी तारीख माँगी गई थी।",
        "paid": "मैं इस कॉल पर भुगतान नहीं देख सकता। डिलीवरी डेस्क जाँच सकता है।",
        "readback": "मैंने {day}, {slot} सुना। हाँ बोलें या पक्का करने के लिए 1 दबाएं। दोबारा चुनने के लिए 2।",
    },
    "ta": {
        "hello": "வணக்கம், இது உங்கள் {brand} டெலிவரி பற்றிய தானியங்கி உதவியாளர்.",
        "menu": "காலைக்கு 1, மதியத்திற்கு 2, மாலைக்கு 3 அழுத்தவும். ஒருவருடன் பேச 0, அழைப்புகளை நிறுத்த 9.",
        "unclear": "மன்னிக்கவும், புரியவில்லை.",
        "unavailable": "மன்னிக்கவும், அந்த நேரம் கிடைக்கவில்லை.",
        "booked": "முடிந்தது. உங்கள் டெலிவரி {day}, {slot} க்கு பதிவு செய்யப்பட்டது. நன்றி.",
        "stopped": "சரி. இனி உங்களைத் தொடர்பு கொள்ள மாட்டோம். நன்றி.",
        "person": "டெலிவரி மேசையிலிருந்து ஒருவர் உங்களைத் தொடர்பு கொள்வார். நன்றி.",
        "link": "முகவரியை தட்டச்சு செய்ய உங்கள் அரட்டையில் இணைப்பை அனுப்பியுள்ளேன். நன்றி.",
        "nolink": "டெலிவரி மேசையிலிருந்து ஒருவர் உதவுவார். நன்றி.",
        "none": "மன்னிக்கவும், குரல் கேட்கவில்லை. டெலிவரி மேசை உங்களைத் தொடர்பு கொள்ளும். நன்றி.",
        "chat_link": "உங்கள் முகவரியை இங்கே தட்டச்சு செய்யவும்: {link}",
        "ask": "எப்போது வேண்டும் என்று சொல்லுங்கள், அல்லது ஒரு பொத்தானை அழுத்தவும்.",
        "when": "எந்த நாள் மற்றும் நேரம் வேண்டும்?",
        "st_hello": "வணக்கம்!",
        "st_who": "நான் {brand} இன் தானியங்கி உதவியாளர், உங்கள் டெலிவரி பற்றி அழைக்கிறேன்.",
        "st_bot": "ஆம், நான் ஒரு தானியங்கி உதவியாளர். ஒருவருடன் பேச எப்போதும் 0 அழுத்தவும்.",
        "st_scam": "இது உங்கள் டெலிவரி பற்றிய உண்மையான அழைப்பு. ஒருவருடன் பேச 0 அழுத்தவும்.",
        "apology": "அதற்கு மன்னிக்கவும்.",
        "no_concession": "மன்னிக்கவும், இதை இந்த அழைப்பில் செய்ய முடியாது.",
        "why_nr": "கூரியரால் உங்களை தொடர்பு கொள்ள முடியவில்லை.",
        "why_addr": "கூரியரால் முகவரியை கண்டுபிடிக்க முடியவில்லை.",
        "why_cod": "வாசலில் பணம் தயாராக இல்லை.",
        "why_ref": "பார்சல் வாசலில் ஏற்கப்படவில்லை.",
        "why_fut": "பிந்தைய டெலிவரி தேதி கேட்கப்பட்டது.",
        "paid": "இந்த அழைப்பில் பணம் செலுத்தியதை என்னால் பார்க்க முடியாது. டெலிவரி மேசை சரிபார்க்கலாம்.",
        "readback": "{day}, {slot} என்று கேட்டேன். ஆம் என்று சொல்லுங்கள் அல்லது உறுதிப்படுத்த 1 அழுத்தவும். மீண்டும் தேர்வு செய்ய 2.",
    },
}


def phone_lang(lang: Lang | None) -> PhoneLang:
    return lang if lang in TEXT else "en"  # unknown, Telugu, Kannada: English


def line(lang: PhoneLang, key: str, **fields: str) -> str:
    return TEXT[lang][key].format(**fields)


def day_word(lang: PhoneLang, day: date, today: date) -> str:
    if day == today:
        return RELATIVE[lang][0]
    if (day - today).days == 1:
        return RELATIVE[lang][1]
    return WEEKDAY[lang][day.weekday()]


def slot_word(lang: PhoneLang, slot: str) -> str:
    return SLOT[lang][slot]


# ---------------------------------------------------------------- TwiML (listening for keys and speech only)


def say(lang: PhoneLang, text: str) -> str:
    return f"<Say {VOICE[lang][0]}>{escape(text)}</Say>"


def gather(lang: PhoneLang, action: str, prompt: str) -> str:
    """Listen for one key press or a spoken reply. The audio is Twilio's to transcribe: we only ever see text."""
    return (
        f'<Gather input="speech dtmf" numDigits="1" timeout="6" speechTimeout="auto" '
        f'language="{VOICE[lang][1]}" action="{escape(action)}" method="POST" actionOnEmptyResult="true">'
        f"{prompt}</Gather>"
    )


def document(*parts: str) -> str:
    return '<?xml version="1.0" encoding="UTF-8"?><Response>' + "".join(parts) + "</Response>"


def hangup() -> str:
    return "<Hangup/>"


# ---------------------------------------------------------------- answering a question on the phone

# The turn function's reply keys that carry a spoken answer. Anything else it asked (a day, a slot, "again") is
# replaced by the phone's own question, so nothing about the order is read out. Only these keys are voiced.
ANSWER_KEYS = ("st_hello", "st_who", "st_bot", "st_scam", "apology", "no_concession")
WHY_BY_REASON = {
    "CUSTOMER_NOT_REACHABLE": "why_nr",
    "ADDRESS_ISSUE": "why_addr",
    "COD_NOT_READY": "why_cod",
    "CUSTOMER_REFUSED": "why_ref",
    "FUTURE_DELIVERY_REQUESTED": "why_fut",
}

_PAID = re.compile(
    r"already\s+paid|paid\s+already|\bi\s*(?:have\s+)?paid\b|\bpay\s+kar\s+diya|pehle\s+hi\s+pay|payment\s+(?:kar|ho)\s+(?:diya|gaya)"
    r"|पहले\s+ही.*(?:दे|भुगतान|पे)|भुगतान\s+कर\s+(?:दिया|चुका)|ஏற்கனவே.*(?:செலுத்த|கட்டி)",
    re.I,
)
_WHY = re.compile(r"\bwhy\b|\bkyu+n?\b|\bkyon\b|क्यों|क्यूँ|क्यूं|ஏன்", re.I)


def phone_question(text: str) -> str | None:
    """A question the turn function does not understand but the phone can answer: "paid" or "why". Only used when
    the turn itself found nothing to act on, so a real day or STOP is never taken for one of these."""
    if _PAID.search(text):
        return "paid"
    if _WHY.search(text):
        return "why"
    return None
