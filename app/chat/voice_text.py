"""What the phone says: fixed sentences per language, each under 20 words, and the TwiML that carries them.

Only the brand and "your delivery" are named. Never the customer's name, an address, the item or an amount: someone
else may pick up. The words are written by us (no model on the phone line) and need a native speaker's review.
Telugu and Kannada fall back to English, as in chat.
"""

# ruff: noqa: E501
from __future__ import annotations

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
        "readback": "I heard {day}, {slot}. Press 1 to confirm, or 2 to choose again.",
        "booked": "Done. Your delivery is booked for {day}, {slot}. Goodbye.",
        "stopped": "Understood. We will not contact you again. Goodbye.",
        "person": "A person from the delivery desk will contact you. Goodbye.",
        "link": "I have sent a link to your chat to type the address. Goodbye.",
        "nolink": "A person from the delivery desk will help with that. Goodbye.",
        "none": "Sorry, I could not hear you. The delivery desk will contact you. Goodbye.",
        "chat_link": "Please type your address here: {link}",
    },
    "hinglish": {
        "hello": "Namaste, yeh aapki {brand} delivery ke baare mein ek automated assistant hai.",
        "menu": "Subah ke liye 1, dopahar 2, shaam 3 dabayein. Insaan ke liye 0. Call band karne ke liye 9.",
        "unclear": "Maaf kijiye, samajh nahin aaya.",
        "unavailable": "Maaf kijiye, yeh samay available nahin hai.",
        "readback": "Maine {day}, {slot} suna. Pakka karne ke liye 1 dabayein, dobara chunne ke liye 2.",
        "booked": "Ho gaya. Aapki delivery {day}, {slot} ke liye book ho gayi hai. Dhanyavaad.",
        "stopped": "Theek hai. Hum aapko dobara sampark nahin karenge. Dhanyavaad.",
        "person": "Delivery desk se koi aapse sampark karega. Dhanyavaad.",
        "link": "Maine address likhne ke liye aapki chat mein link bhej diya hai. Dhanyavaad.",
        "nolink": "Delivery desk se koi isme madad karega. Dhanyavaad.",
        "none": "Maaf kijiye, aawaz nahin aayi. Delivery desk aapse sampark karega. Dhanyavaad.",
        "chat_link": "Kripya apna address yahan likhein: {link}",
    },
    "hi": {
        "hello": "नमस्ते, यह आपकी {brand} डिलीवरी के बारे में एक स्वचालित सहायक है।",
        "menu": "सुबह के लिए 1, दोपहर 2, शाम 3 दबाएं। व्यक्ति के लिए 0। कॉल बंद करने के लिए 9।",
        "unclear": "क्षमा करें, समझ नहीं आया।",
        "unavailable": "क्षमा करें, यह समय उपलब्ध नहीं है।",
        "readback": "मैंने {day}, {slot} सुना। पक्का करने के लिए 1 दबाएं, दोबारा चुनने के लिए 2।",
        "booked": "हो गया। आपकी डिलीवरी {day}, {slot} के लिए बुक हो गई है। धन्यवाद।",
        "stopped": "ठीक है। हम आपसे दोबारा संपर्क नहीं करेंगे। धन्यवाद।",
        "person": "डिलीवरी डेस्क से कोई आपसे संपर्क करेगा। धन्यवाद।",
        "link": "मैंने पता लिखने के लिए आपकी चैट में लिंक भेज दिया है। धन्यवाद।",
        "nolink": "डिलीवरी डेस्क से कोई इसमें मदद करेगा। धन्यवाद।",
        "none": "क्षमा करें, आवाज़ नहीं आई। डिलीवरी डेस्क आपसे संपर्क करेगा। धन्यवाद।",
        "chat_link": "कृपया अपना पता यहाँ लिखें: {link}",
    },
    "ta": {
        "hello": "வணக்கம், இது உங்கள் {brand} டெலிவரி பற்றிய தானியங்கி உதவியாளர்.",
        "menu": "காலைக்கு 1, மதியத்திற்கு 2, மாலைக்கு 3 அழுத்தவும். ஒருவருடன் பேச 0, அழைப்புகளை நிறுத்த 9.",
        "unclear": "மன்னிக்கவும், புரியவில்லை.",
        "unavailable": "மன்னிக்கவும், அந்த நேரம் கிடைக்கவில்லை.",
        "readback": "{day}, {slot} என்று கேட்டேன். உறுதிப்படுத்த 1, மீண்டும் தேர்வு செய்ய 2 அழுத்தவும்.",
        "booked": "முடிந்தது. உங்கள் டெலிவரி {day}, {slot} க்கு பதிவு செய்யப்பட்டது. நன்றி.",
        "stopped": "சரி. இனி உங்களைத் தொடர்பு கொள்ள மாட்டோம். நன்றி.",
        "person": "டெலிவரி மேசையிலிருந்து ஒருவர் உங்களைத் தொடர்பு கொள்வார். நன்றி.",
        "link": "முகவரியை தட்டச்சு செய்ய உங்கள் அரட்டையில் இணைப்பை அனுப்பியுள்ளேன். நன்றி.",
        "nolink": "டெலிவரி மேசையிலிருந்து ஒருவர் உதவுவார். நன்றி.",
        "none": "மன்னிக்கவும், குரல் கேட்கவில்லை. டெலிவரி மேசை உங்களைத் தொடர்பு கொள்ளும். நன்றி.",
        "chat_link": "உங்கள் முகவரியை இங்கே தட்டச்சு செய்யவும்: {link}",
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
