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
        "en": "Hi! This is {brand}'s delivery team. We could not deliver your {item} (amount due ₹{amount}) because we could not reach you. When should we try again? We can deliver from {start} up to 3 days ahead (not on Sundays), in the morning, afternoon or evening.",
        "hinglish": "Namaste! Main {brand} ki delivery team se hoon. Aapka {item} (baaki rakam ₹{amount}) deliver nahi ho paya kyunki aap tak pahunch nahi paaye. Dobara kab try karein? Hum {start} se 3 din tak (Sunday chhodkar) subah, dopahar ya shaam ko deliver kar sakte hain.",
        "hi": "नमस्ते! मैं {brand} की डिलीवरी टीम से बोल रहा हूँ। आपका {item} (बकाया राशि ₹{amount}) डिलीवर नहीं हो सका क्योंकि हम आप तक पहुँच नहीं पाए। दोबारा कब कोशिश करें? हम {start} से 3 दिन तक (रविवार छोड़कर) सुबह, दोपहर या शाम को डिलीवर कर सकते हैं।",
        "ta": "வணக்கம்! நான் {brand} டெலிவரி குழுவிலிருந்து பேசுகிறேன். உங்கள் {item} (செலுத்த வேண்டிய தொகை ₹{amount}) உங்களை தொடர்பு கொள்ள முடியாததால் டெலிவரி செய்ய முடியவில்லை. மீண்டும் எப்போது முயற்சிக்கலாம்? {start} முதல் 3 நாட்களுக்குள் (ஞாயிறு தவிர) காலை, மதியம் அல்லது மாலை டெலிவரி செய்யலாம்.",
    },
    "open_future": {
        "en": "Hi! This is {brand}'s delivery team about your {item} (amount due ₹{amount}). You asked for a later delivery. Which day and time slot suits you? We can deliver from {start} up to 3 days ahead (not on Sundays), in the morning, afternoon or evening.",
        "hinglish": "Namaste! Main {brand} ki delivery team se hoon, aapke {item} (baaki rakam ₹{amount}) ke baare mein. Aapne baad mein delivery maangi thi. Kaunsa din aur slot theek rahega? Hum {start} se 3 din tak (Sunday chhodkar) subah, dopahar ya shaam ko deliver kar sakte hain.",
        "hi": "नमस्ते! मैं {brand} की डिलीवरी टीम से बोल रहा हूँ, आपके {item} (बकाया राशि ₹{amount}) के बारे में। आपने बाद में डिलीवरी मांगी थी। कौन सा दिन और समय ठीक रहेगा? हम {start} से 3 दिन तक (रविवार छोड़कर) सुबह, दोपहर या शाम को डिलीवर कर सकते हैं।",
        "ta": "வணக்கம்! நான் {brand} டெலிவரி குழுவிலிருந்து பேசுகிறேன், உங்கள் {item} (செலுத்த வேண்டிய தொகை ₹{amount}) பற்றி. நீங்கள் பிறகு டெலிவரி கேட்டிருந்தீர்கள். எந்த நாள், எந்த நேரம் வசதியாக இருக்கும்? {start} முதல் 3 நாட்களுக்குள் (ஞாயிறு தவிர) காலை, மதியம் அல்லது மாலை டெலிவரி செய்யலாம்.",
    },
    "open_other": {
        "en": "Hi! This is {brand}'s delivery team. We could not deliver your {item} (amount due ₹{amount}). Please tell us how we can help.",
        "hinglish": "Namaste! Main {brand} ki delivery team se hoon. Aapka {item} (baaki rakam ₹{amount}) deliver nahi ho paya. Bataiye hum kaise madad kar sakte hain.",
        "hi": "नमस्ते! मैं {brand} की डिलीवरी टीम से बोल रहा हूँ। आपका {item} (बकाया राशि ₹{amount}) डिलीवर नहीं हो सका। कृपया बताइए हम कैसे मदद कर सकते हैं।",
        "ta": "வணக்கம்! நான் {brand} டெலிவரி குழுவிலிருந்து பேசுகிறேன். உங்கள் {item} (செலுத்த வேண்டிய தொகை ₹{amount}) டெலிவரி செய்ய முடியவில்லை. நாங்கள் எப்படி உதவலாம் என்று சொல்லுங்கள்.",
    },
    "open_cod": {
        "en": "Hi! This is {brand}'s delivery team. We could not deliver your {item} (amount due ₹{amount}) because cash was not ready. You can pay online instead: we will switch the order to prepaid and you will receive a payment link. Or we can try again on another day. Which would you like?",
        "hinglish": "Namaste! Main {brand} ki delivery team se hoon. Aapka {item} (baaki rakam ₹{amount}) deliver nahi ho paya kyunki cash ready nahi tha. Aap online pay kar sakte hain: hum order ko prepaid kar denge aur aapko payment link milega. Ya hum kisi aur din dobara try kar sakte hain. Aapko kya chahiye?",
        "hi": "नमस्ते! मैं {brand} की डिलीवरी टीम से बोल रहा हूँ। आपका {item} (बकाया राशि ₹{amount}) डिलीवर नहीं हो सका क्योंकि कैश तैयार नहीं था। आप ऑनलाइन भुगतान कर सकते हैं: हम ऑर्डर को प्रीपेड कर देंगे और आपको पेमेंट लिंक मिलेगा। या हम किसी और दिन दोबारा कोशिश कर सकते हैं। आप क्या चाहेंगे?",
        "ta": "வணக்கம்! நான் {brand} டெலிவரி குழுவிலிருந்து பேசுகிறேன். பணம் தயாராக இல்லாததால் உங்கள் {item} (செலுத்த வேண்டிய தொகை ₹{amount}) டெலிவரி செய்ய முடியவில்லை. நீங்கள் ஆன்லைனில் செலுத்தலாம்: ஆர்டரை பிரீபெய்டு ஆக மாற்றுவோம், உங்களுக்கு பேமெண்ட் லிங்க் வரும். அல்லது வேறு நாளில் மீண்டும் முயற்சிக்கலாம். எது வேண்டும்?",
    },
    "offer_prepaid": {
        "en": "No problem. You can pay online instead: we will switch the order to prepaid and you will receive a payment link. Or we can try again on another day. Which would you like?",
        "hinglish": "Koi baat nahi. Aap online pay kar sakte hain: hum order ko prepaid kar denge aur aapko payment link milega. Ya hum kisi aur din dobara try kar sakte hain. Aapko kya chahiye?",
        "hi": "कोई बात नहीं। आप ऑनलाइन भुगतान कर सकते हैं: हम ऑर्डर को प्रीपेड कर देंगे और आपको पेमेंट लिंक मिलेगा। या हम किसी और दिन दोबारा कोशिश कर सकते हैं। आप क्या चाहेंगे?",
        "ta": "பரவாயில்லை. நீங்கள் ஆன்லைனில் செலுத்தலாம்: ஆர்டரை பிரீபெய்டு ஆக மாற்றுவோம், உங்களுக்கு பேமெண்ட் லிங்க் வரும். அல்லது வேறு நாளில் மீண்டும் முயற்சிக்கலாம். எது வேண்டும்?",
    },
    "propose_prepaid": {
        "en": "Shall I switch this order to prepaid? You will then receive a payment link to pay online. Reply YES to confirm, or NO to choose another day instead.",
        "hinglish": "Kya main is order ko prepaid kar doon? Phir aapko online pay karne ke liye payment link milega. Confirm karne ke liye YES likhiye, ya NO likhiye aur kisi aur din ka chunav kariye.",
        "hi": "क्या मैं इस ऑर्डर को प्रीपेड कर दूँ? फिर आपको ऑनलाइन भुगतान के लिए पेमेंट लिंक मिलेगा। पुष्टि के लिए YES लिखिए, या NO लिखकर कोई और दिन चुनिए।",
        "ta": "இந்த ஆர்டரை பிரீபெய்டு ஆக மாற்றலாமா? பிறகு ஆன்லைனில் செலுத்த உங்களுக்கு பேமெண்ட் லிங்க் வரும். உறுதிப்படுத்த YES என்றும், வேறு நாளைத் தேர்ந்தெடுக்க NO என்றும் அனுப்புங்கள்.",
    },
    "pay_done_ask_when": {
        "en": "Done, your order is now set to prepaid. You will receive a payment link; please pay using that link. Which day and time slot (morning, afternoon or evening) should we deliver? We can deliver from {start} up to 3 days ahead (not on Sundays).",
        "hinglish": "Ho gaya, aapka order ab prepaid hai. Aapko payment link milega; kripya usi link se pay kijiye. Kaunsa din aur slot (subah, dopahar ya shaam) chahiye? Hum {start} se 3 din tak (Sunday chhodkar) deliver kar sakte hain.",
        "hi": "हो गया, आपका ऑर्डर अब प्रीपेड है। आपको पेमेंट लिंक मिलेगा; कृपया उसी लिंक से भुगतान कीजिए। कौन सा दिन और समय (सुबह, दोपहर या शाम) चाहिए? हम {start} से 3 दिन तक (रविवार छोड़कर) डिलीवर कर सकते हैं।",
        "ta": "முடிந்தது, உங்கள் ஆர்டர் இப்போது பிரீபெய்டு. உங்களுக்கு பேமெண்ட் லிங்க் வரும்; அந்த லிங்க் மூலம் செலுத்துங்கள். எந்த நாள், எந்த நேரம் (காலை, மதியம் அல்லது மாலை) டெலிவரி செய்யலாம்? {start} முதல் 3 நாட்களுக்குள் (ஞாயிறு தவிர) டெலிவரி செய்யலாம்.",
    },
    "pay_done_booked": {
        "en": "Done, your order is now set to prepaid. You will receive a payment link; please pay using that link. Your delivery is booked for {date}, {slot}.",
        "hinglish": "Ho gaya, aapka order ab prepaid hai. Aapko payment link milega; kripya usi link se pay kijiye. Aapki delivery {date}, {slot} ke liye book hai.",
        "hi": "हो गया, आपका ऑर्डर अब प्रीपेड है। आपको पेमेंट लिंक मिलेगा; कृपया उसी लिंक से भुगतान कीजिए। आपकी डिलीवरी {date}, {slot} के लिए बुक है।",
        "ta": "முடிந்தது, உங்கள் ஆர்டர் இப்போது பிரீபெய்டு. உங்களுக்கு பேமெண்ட் லிங்க் வரும்; அந்த லிங்க் மூலம் செலுத்துங்கள். உங்கள் டெலிவரி {date}, {slot} அன்று பதிவாகியுள்ளது.",
    },
    "open_address": {
        "en": "Hi! This is {brand}'s delivery team. We could not deliver your {item} (amount due ₹{amount}) because of a problem with the address. Is this your delivery address: {address}? Reply YES if it is correct, or send the correct address.",
        "hinglish": "Namaste! Main {brand} ki delivery team se hoon. Address mein problem ki wajah se aapka {item} (baaki rakam ₹{amount}) deliver nahi ho paya. Kya yeh aapka delivery address hai: {address}? Sahi ho toh YES likhiye, nahi toh sahi address bhejiye.",
        "hi": "नमस्ते! मैं {brand} की डिलीवरी टीम से बोल रहा हूँ। पते में समस्या के कारण आपका {item} (बकाया राशि ₹{amount}) डिलीवर नहीं हो सका। क्या यह आपका डिलीवरी पता है: {address}? सही हो तो YES लिखिए, नहीं तो सही पता भेजिए।",
        "ta": "வணக்கம்! நான் {brand} டெலிவரி குழுவிலிருந்து பேசுகிறேன். முகவரி சிக்கலால் உங்கள் {item} (செலுத்த வேண்டிய தொகை ₹{amount}) டெலிவரி செய்ய முடியவில்லை. இது உங்கள் டெலிவரி முகவரியா: {address}? சரியாக இருந்தால் YES என்று அனுப்புங்கள், இல்லையெனில் சரியான முகவரியை அனுப்புங்கள்.",
    },
    "confirm_address": {
        "en": "Before I book, is this your delivery address: {address}? Reply YES if it is correct, or send the correct address.",
        "hinglish": "Book karne se pehle, kya yeh aapka delivery address hai: {address}? Sahi ho toh YES likhiye, nahi toh sahi address bhejiye.",
        "hi": "बुक करने से पहले, क्या यह आपका डिलीवरी पता है: {address}? सही हो तो YES लिखिए, नहीं तो सही पता भेजिए।",
        "ta": "பதிவு செய்வதற்கு முன், இது உங்கள் டெலிவரி முகவரியா: {address}? சரியாக இருந்தால் YES என்று அனுப்புங்கள், இல்லையெனில் சரியான முகவரியை அனுப்புங்கள்.",
    },
    "address_ok": {
        "en": "Thank you, the address is confirmed.",
        "hinglish": "Dhanyavaad, address confirm ho gaya.",
        "hi": "धन्यवाद, पता पक्का हो गया।",
        "ta": "நன்றி, முகவரி உறுதிப்படுத்தப்பட்டது.",
    },
    "ask_address": {
        "en": "Please send the correct address. I still need: {missing}.",
        "hinglish": "Kripya sahi address bhejiye. Mujhe abhi chahiye: {missing}.",
        "hi": "कृपया सही पता भेजिए। मुझे अभी चाहिए: {missing}।",
        "ta": "சரியான முகவரியை அனுப்புங்கள். எனக்கு இன்னும் தேவை: {missing}.",
    },
    "bad_pincode": {
        "en": "That pincode does not look right: it should be 6 digits. Please send it again.",
        "hinglish": "Yeh pincode sahi nahi lag raha: yeh 6 digit ka hona chahiye. Kripya dobara bhejiye.",
        "hi": "यह पिनकोड सही नहीं लग रहा: यह 6 अंकों का होना चाहिए। कृपया दोबारा भेजिए।",
        "ta": "இந்த பின்கோடு சரியாக இல்லை: இது 6 இலக்கமாக இருக்க வேண்டும். மீண்டும் அனுப்புங்கள்.",
    },
    "pincode_not_served": {
        "en": "Sorry, we cannot deliver to that pincode. Please check it and send the correct one.",
        "hinglish": "Maaf kijiye, hum us pincode par deliver nahi kar sakte. Kripya check karke sahi pincode bhejiye.",
        "hi": "माफ़ कीजिए, हम उस पिनकोड पर डिलीवर नहीं कर सकते। कृपया जाँचकर सही पिनकोड भेजिए।",
        "ta": "மன்னிக்கவும், அந்த பின்கோடுக்கு எங்களால் டெலிவரி செய்ய முடியாது. சரிபார்த்து சரியானதை அனுப்புங்கள்.",
    },
    "confirm_new_address": {
        "en": "Shall I update your delivery address to: {address}? Reply YES to confirm.",
        "hinglish": "Kya main aapka delivery address update kar doon: {address}? Confirm karne ke liye YES likhiye.",
        "hi": "क्या मैं आपका डिलीवरी पता अपडेट कर दूँ: {address}? पक्का करने के लिए YES लिखिए।",
        "ta": "உங்கள் டெலிவரி முகவரியை இதற்கு மாற்றட்டுமா: {address}? உறுதிப்படுத்த YES என்று அனுப்புங்கள்.",
    },
    "address_updated": {
        "en": "Done, your address is updated.",
        "hinglish": "Ho gaya, aapka address update ho gaya hai.",
        "hi": "हो गया, आपका पता अपडेट हो गया है।",
        "ta": "முடிந்தது, உங்கள் முகவரி புதுப்பிக்கப்பட்டது.",
    },
    "open_refused": {
        "en": "Hi! This is {brand}'s delivery team. Your {item} (amount due ₹{amount}) could not be delivered because it was refused at the door. Could you tell us why? We can deliver again on another day, or arrange a return.",
        "hinglish": "Namaste! Main {brand} ki delivery team se hoon. Aapka {item} (baaki rakam ₹{amount}) deliver nahi ho paya kyunki darwaze par mana kar diya gaya. Kya aap bata sakte hain kyun? Hum kisi aur din dobara deliver kar sakte hain, ya return arrange kar sakte hain.",
        "hi": "नमस्ते! मैं {brand} की डिलीवरी टीम से बोल रहा हूँ। आपका {item} (बकाया राशि ₹{amount}) डिलीवर नहीं हो सका क्योंकि दरवाज़े पर मना कर दिया गया। क्या आप बता सकते हैं क्यों? हम किसी और दिन दोबारा डिलीवर कर सकते हैं, या रिटर्न की व्यवस्था कर सकते हैं।",
        "ta": "வணக்கம்! நான் {brand} டெலிவரி குழுவிலிருந்து பேசுகிறேன். உங்கள் {item} (செலுத்த வேண்டிய தொகை ₹{amount}) வாசலில் மறுக்கப்பட்டதால் டெலிவரி செய்ய முடியவில்லை. ஏன் என்று சொல்ல முடியுமா? வேறொரு நாளில் மீண்டும் டெலிவரி செய்யலாம், அல்லது திரும்பப் பெற ஏற்பாடு செய்யலாம்.",
    },
    "offer_options": {
        "en": "Would you like us to deliver again on another day, or arrange a return? Tell me a day and time slot, or say return.",
        "hinglish": "Kya hum kisi aur din dobara deliver karein, ya return arrange karein? Din aur slot bataiye, ya return likhiye.",
        "hi": "क्या हम किसी और दिन दोबारा डिलीवर करें, या रिटर्न की व्यवस्था करें? दिन और समय बताइए, या रिटर्न लिखिए।",
        "ta": "வேறொரு நாளில் மீண்டும் டெலிவரி செய்யவா, அல்லது திரும்பப் பெற ஏற்பாடு செய்யவா? நாள், நேரம் சொல்லுங்கள், அல்லது ரிட்டர்ன் என்று சொல்லுங்கள்.",
    },
    "propose_rto": {
        "en": "I can arrange for this order to go back to the seller. Reply YES to confirm, or tell me a day and time slot to deliver again.",
        "hinglish": "Main yeh order seller ko wapas bhejne ka arrangement kar sakta hoon. Confirm karne ke liye YES likhiye, ya dobara delivery ke liye din aur slot bataiye.",
        "hi": "मैं यह ऑर्डर विक्रेता को वापस भेजने की व्यवस्था कर सकता हूँ। पक्का करने के लिए YES लिखिए, या दोबारा डिलीवरी के लिए दिन और समय बताइए।",
        "ta": "இந்த ஆர்டரை விற்பனையாளருக்குத் திருப்பி அனுப்ப ஏற்பாடு செய்யலாம். உறுதிப்படுத்த YES என்று அனுப்புங்கள், அல்லது மீண்டும் டெலிவரிக்கு நாள், நேரம் சொல்லுங்கள்.",
    },
    "rto_done": {
        "en": "Done. This order will go back to the seller. Thank you.",
        "hinglish": "Ho gaya. Yeh order seller ko wapas jayega. Dhanyavaad.",
        "hi": "हो गया। यह ऑर्डर विक्रेता को वापस जाएगा। धन्यवाद।",
        "ta": "முடிந்தது. இந்த ஆர்டர் விற்பனையாளருக்குத் திருப்பி அனுப்பப்படும். நன்றி.",
    },
    "ask_when": {
        "en": "Which day and time slot would you like? We can deliver from {start} up to 3 days ahead (not on Sundays), in the morning, afternoon or evening.",
        "hinglish": "Kaunsa din aur slot chahiye? Hum {start} se 3 din tak (Sunday chhodkar) subah, dopahar ya shaam ko deliver kar sakte hain.",
        "hi": "कौन सा दिन और समय चाहिए? हम {start} से 3 दिन तक (रविवार छोड़कर) सुबह, दोपहर या शाम को डिलीवर कर सकते हैं।",
        "ta": "எந்த நாள், எந்த நேரம் வேண்டும்? {start} முதல் 3 நாட்களுக்குள் (ஞாயிறு தவிர) காலை, மதியம் அல்லது மாலை டெலிவரி செய்யலாம்.",
    },
    "ask_day": {
        "en": "Which day would you like? We can deliver from {start} up to 3 days ahead, except Sundays.",
        "hinglish": "Kaunsa din chahiye? Hum {start} se 3 din tak deliver kar sakte hain, Sunday ko chhodkar.",
        "hi": "कौन सा दिन चाहिए? हम {start} से 3 दिन तक डिलीवर कर सकते हैं, रविवार को छोड़कर।",
        "ta": "எந்த நாள் வேண்டும்? {start} முதல் 3 நாட்களுக்குள் டெலிவரி செய்யலாம், ஞாயிறு தவிர.",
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
        "en": "Sorry, we can only re-attempt from {start} up to 3 days ahead, and not on Sundays. Which day would you like?",
        "hinglish": "Maaf kijiye, hum sirf {start} se 3 din tak delivery kar sakte hain, Sunday ko nahi. Kaunsa din theek rahega?",
        "hi": "माफ़ कीजिए, हम सिर्फ़ {start} से 3 दिन तक डिलीवरी कर सकते हैं, रविवार को नहीं। कौन सा दिन ठीक रहेगा?",
        "ta": "மன்னிக்கவும், {start} முதல் 3 நாட்களுக்குள் மட்டுமே டெலிவரி செய்ய முடியும், ஞாயிறு அல்ல. எந்த நாள் வசதி?",
    },
    "st_hello": {
        "en": "Hello! I'm the automated delivery assistant for {brand}.",
        "hinglish": "Namaste! Main {brand} ka automated delivery assistant hoon.",
        "hi": "नमस्ते! मैं {brand} का स्वचालित डिलीवरी सहायक हूँ।",
        "ta": "வணக்கம்! நான் {brand}-இன் தானியங்கி டெலிவரி உதவியாளர்.",
    },
    "st_who": {
        "en": "I'm the automated delivery assistant for {brand}. I'm writing about your {item} delivery.",
        "hinglish": "Main {brand} ka automated delivery assistant hoon. Aapke {item} ki delivery ke baare mein likh raha hoon.",
        "hi": "मैं {brand} का स्वचालित डिलीवरी सहायक हूँ। आपके {item} की डिलीवरी के बारे में लिख रहा हूँ।",
        "ta": "நான் {brand}-இன் தானியங்கி டெலிவரி உதவியாளர். உங்கள் {item} டெலிவரி பற்றி எழுதுகிறேன்.",
    },
    "st_bot": {
        "en": "I'm an automated assistant for {brand}, not a person.",
        "hinglish": "Main {brand} ka automated assistant hoon, koi insaan nahi.",
        "hi": "मैं {brand} का स्वचालित सहायक हूँ, कोई इंसान नहीं।",
        "ta": "நான் {brand}-இன் தானியங்கி உதவியாளர், மனிதர் அல்ல.",
    },
    "st_scam": {
        "en": "I understand the worry. This is a genuine message from {brand}'s automated delivery assistant about your {item} delivery.",
        "hinglish": "Aapki chinta samajh sakta hoon. Yeh {brand} ke automated delivery assistant ka asli message hai, aapke {item} ki delivery ke baare mein.",
        "hi": "आपकी चिंता समझता हूँ। यह {brand} के स्वचालित डिलीवरी सहायक का असली संदेश है, आपके {item} की डिलीवरी के बारे में।",
        "ta": "உங்கள் கவலை புரிகிறது. இது {brand}-இன் தானியங்கி டெலிவரி உதவியாளரிடமிருந்து வரும் உண்மையான செய்தி, உங்கள் {item} டெலிவரி பற்றியது.",
    },
    "apology": {
        "en": "I'm sorry about that, and I understand your frustration.",
        "hinglish": "Aapko jo pareshani hui uske liye maaf kijiye, main aapki naraazgi samajhta hoon.",
        "hi": "आपको जो परेशानी हुई उसके लिए क्षमा कीजिए, मैं आपकी नाराज़गी समझता हूँ।",
        "ta": "உங்களுக்கு ஏற்பட்ட சிரமத்திற்கு வருந்துகிறேன், உங்கள் கோபம் புரிகிறது.",
    },
    "type_please": {
        "en": "Sorry, I can't play voice notes or open files here. Please type your message.",
        "hinglish": "Maaf kijiye, main yahan voice note ya file nahi khol sakta. Kripya apna message type karke bhejiye.",
        "hi": "माफ़ कीजिए, मैं यहाँ वॉइस नोट या फ़ाइल नहीं खोल सकता। कृपया अपना संदेश टाइप करके भेजिए।",
        "ta": "மன்னிக்கவும், இங்கே குரல் செய்தி அல்லது கோப்புகளை என்னால் திறக்க முடியாது. தயவுசெய்து உங்கள் செய்தியை தட்டச்சு செய்து அனுப்புங்கள்.",
    },
    "type_address": {
        "en": "Thanks for the location. I can't use a pin here, so please type the delivery address instead: house number, landmark and pincode.",
        "hinglish": "Location ke liye shukriya. Main yahan pin use nahi kar sakta, kripya delivery address type karke bhejiye: ghar ka number, landmark aur pincode.",
        "hi": "लोकेशन के लिए धन्यवाद। मैं यहाँ पिन का उपयोग नहीं कर सकता, कृपया डिलीवरी का पता टाइप करके भेजिए: मकान नंबर, लैंडमार्क और पिनकोड।",
        "ta": "இருப்பிடத்திற்கு நன்றி. இங்கே பின்னைப் பயன்படுத்த முடியாது, தயவுசெய்து டெலிவரி முகவரியை தட்டச்சு செய்யுங்கள்: வீட்டு எண், அடையாளம் மற்றும் பின்கோடு.",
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
    "pincode_pending": {
        "en": "Thanks, I have your address and pincode. I could not check the pincode with our system just now, so I will try again and then show you the address to confirm.",
        "hinglish": "Shukriya, mere paas aapka address aur pincode hai. Abhi system mein pincode check nahi ho paya, main dobara check karke aapko address confirm karne ke liye dikhaunga.",
        "hi": "धन्यवाद, मेरे पास आपका पता और पिनकोड है। अभी सिस्टम में पिनकोड जाँचा नहीं जा सका, मैं दोबारा जाँचकर आपको पता पक्का करने के लिए दिखाऊँगा।",
        "ta": "நன்றி, உங்கள் முகவரியும் பின்கோடும் என்னிடம் உள்ளது. இப்போது பின்கோடை சரிபார்க்க முடியவில்லை, மீண்டும் சரிபார்த்து முகவரியை உறுதிப்படுத்த காட்டுகிறேன்.",
    },
    "reminder": {
        "en": "A gentle reminder about your {item} delivery from {brand}: please reply to my last message when you can. Reply STOP to opt out.",
        "hinglish": "{brand} se aapke {item} ki delivery ke baare mein ek chhota sa reminder: kripya jab ho sake mere pichhle message ka jawab dijiye. Rokna ho to STOP likhiye.",
        "hi": "{brand} से आपके {item} की डिलीवरी के बारे में एक छोटा सा अनुस्मारक: कृपया समय मिलने पर मेरे पिछले संदेश का उत्तर दीजिए। रोकने के लिए STOP लिखिए।",
        "ta": "{brand}-இலிருந்து உங்கள் {item} டெலிவரி பற்றிய நினைவூட்டல்: முடிந்தபோது எனது முந்தைய செய்திக்கு பதில் அளியுங்கள். நிறுத்த STOP என்று எழுதுங்கள்.",
    },
    "checking": {
        "en": "I am checking this with our delivery system. Our team will confirm shortly.",
        "hinglish": "Main yeh hamare delivery system mein check kar raha hoon. Hamari team jaldi confirm karegi.",
        "hi": "मैं इसे हमारे डिलीवरी सिस्टम में जाँच रहा हूँ। हमारी टीम जल्द ही पुष्टि करेगी।",
        "ta": "இதை எங்கள் டெலிவரி அமைப்பில் சரிபார்க்கிறேன். எங்கள் குழு விரைவில் உறுதிப்படுத்தும்.",
    },
}


T.update(
    {
        "slot_passed": {
            "en": "Sorry, that slot has already gone for today. Today I can still book: {slots}. Or tell me another day.",
            "hinglish": "Maaf kijiye, aaj ka woh slot nikal chuka hai. Aaj main yeh slot book kar sakta hoon: {slots}. Ya koi aur din bataiye.",
            "hi": "माफ़ कीजिए, आज का वह स्लॉट निकल चुका है। आज मैं ये स्लॉट बुक कर सकता हूँ: {slots}। या कोई और दिन बताइए।",
            "ta": "மன்னிக்கவும், இன்றைய அந்த நேரம் முடிந்துவிட்டது. இன்று நான் இவற்றை பதிவு செய்ய முடியும்: {slots}. அல்லது வேறு நாளைச் சொல்லுங்கள்.",
        },
        "none_today": {
            "en": "Sorry, no delivery slot is left today. We can deliver from tomorrow, up to 3 days ahead (not on Sundays), in the morning, afternoon or evening. Which day and slot would you like?",
            "hinglish": "Maaf kijiye, aaj ke liye koi slot bacha nahi hai. Hum kal se 3 din tak (Sunday chhodkar) subah, dopahar ya shaam ko deliver kar sakte hain. Kaunsa din aur slot chahiye?",
            "hi": "माफ़ कीजिए, आज के लिए कोई स्लॉट नहीं बचा है। हम कल से 3 दिन तक (रविवार छोड़कर) सुबह, दोपहर या शाम को डिलीवर कर सकते हैं। कौन सा दिन और स्लॉट चाहिए?",
            "ta": "மன்னிக்கவும், இன்று டெலிவரிக்கு நேரம் மீதமில்லை. நாளை முதல் 3 நாட்களுக்குள் (ஞாயிறு தவிர) காலை, மதியம் அல்லது மாலை டெலிவரி செய்யலாம். எந்த நாள், எந்த நேரம் வேண்டும்?",
        },
        "ask_ampm": {
            "en": "Sorry, I could not tell which time you mean. We deliver in three slots: morning, afternoon or evening. Which slot would you like?",
            "hinglish": "Maaf kijiye, mujhe samajh nahi aaya aap kaunsa time keh rahe hain. Hum teen slot mein deliver karte hain: subah, dopahar ya shaam. Kaunsa slot chahiye?",
            "hi": "माफ़ कीजिए, मैं समझ नहीं पाया कि आप कौन सा समय कह रहे हैं। हम तीन स्लॉट में डिलीवर करते हैं: सुबह, दोपहर या शाम। कौन सा स्लॉट चाहिए?",
            "ta": "மன்னிக்கவும், நீங்கள் எந்த நேரத்தைக் குறிப்பிடுகிறீர்கள் என்று புரியவில்லை. நாங்கள் மூன்று நேரங்களில் டெலிவரி செய்கிறோம்: காலை, மதியம் அல்லது மாலை. எது வேண்டும்?",
        },
        "night_time": {
            "en": "Sorry, we do not deliver at night. We deliver in three slots: morning, afternoon or evening. Which slot would you like?",
            "hinglish": "Maaf kijiye, hum raat ko deliver nahi karte. Hum teen slot mein deliver karte hain: subah, dopahar ya shaam. Kaunsa slot chahiye?",
            "hi": "माफ़ कीजिए, हम रात में डिलीवरी नहीं करते। हम तीन स्लॉट में डिलीवर करते हैं: सुबह, दोपहर या शाम। कौन सा स्लॉट चाहिए?",
            "ta": "மன்னிக்கவும், இரவில் நாங்கள் டெலிவரி செய்வதில்லை. நாங்கள் மூன்று நேரங்களில் டெலிவரி செய்கிறோம்: காலை, மதியம் அல்லது மாலை. எது வேண்டும்?",
        },
        "confirm_from_time": {
            "en": "We deliver in slots, not at exact times. That falls in the {slot} slot. Shall I book the re-attempt for {date}, {slot}? Reply YES to confirm.",
            "hinglish": "Hum slot mein deliver karte hain, theek time par nahi. Woh {slot} slot mein aata hai. Kya main {date}, {slot} ke liye re-attempt book kar doon? Confirm karne ke liye YES likhiye.",
            "hi": "हम स्लॉट में डिलीवर करते हैं, सटीक समय पर नहीं। वह {slot} स्लॉट में आता है। क्या मैं {date}, {slot} के लिए री-अटेम्प्ट बुक कर दूँ? पुष्टि के लिए YES लिखें।",
            "ta": "நாங்கள் நேர இடைவெளியில் டெலிவரி செய்கிறோம், சரியான நேரத்தில் அல்ல. அது {slot} நேரத்தில் வரும். {date}, {slot} க்கு மீண்டும் டெலிவரி பதிவு செய்யட்டுமா? உறுதிப்படுத்த YES என்று அனுப்புங்கள்.",
        },
    }
)

T.update(
    {
        "no_concession": {
            "en": "Sorry, I can't arrange that here. I can help with your delivery.",
            "hinglish": "Maaf kijiye, yeh main yahan nahi kar sakta. Main aapki delivery mein madad kar sakta hoon.",
            "hi": "माफ़ कीजिए, यह मैं यहाँ नहीं कर सकता। मैं आपकी डिलीवरी में मदद कर सकता हूँ।",
            "ta": "மன்னிக்கவும், இதை இங்கே என்னால் செய்ய முடியாது. உங்கள் டெலிவரிக்கு நான் உதவ முடியும்.",
        },
    }
)

# Shorter wording for a question we are about to ask a second time in a row (see AGAIN_OF).
T.update(
    {
        "clarify_again": {
            "en": "Sorry, I still could not tell what you need. Please tell me one day and one slot (morning, afternoon or evening), for example tomorrow evening.",
            "hinglish": "Maaf kijiye, mujhe abhi bhi samajh nahi aaya. Kripya ek din aur ek slot (subah, dopahar ya shaam) bataiye, jaise kal shaam.",
            "hi": "माफ़ कीजिए, मुझे अब भी समझ नहीं आया। कृपया एक दिन और एक स्लॉट (सुबह, दोपहर या शाम) बताइए, जैसे कल शाम।",
            "ta": "மன்னிக்கவும், எனக்கு இன்னும் புரியவில்லை. ஒரு நாள், ஒரு நேரம் (காலை, மதியம் அல்லது மாலை) சொல்லுங்கள், உதாரணமாக நாளை மாலை.",
        },
        "offer_prepaid_again": {
            "en": "To pay online, just say pay online. Or tell me another day and slot and I will book that instead.",
            "hinglish": "Online pay karne ke liye bas likhiye pay online. Ya koi aur din aur slot bataiye, main wahi book kar dunga.",
            "hi": "ऑनलाइन भुगतान के लिए बस लिखिए pay online। या कोई और दिन और स्लॉट बताइए, मैं वही बुक कर दूँगा।",
            "ta": "ஆன்லைனில் செலுத்த pay online என்று எழுதுங்கள். அல்லது வேறு நாள், நேரம் சொல்லுங்கள், அதையே பதிவு செய்கிறேன்.",
        },
        "propose_prepaid_again": {
            "en": "To pay online, just reply YES and I will switch this order to prepaid; you will get a payment link. Or reply NO to pick another day.",
            "hinglish": "Online pay karne ke liye bas YES likhiye, main order prepaid kar dunga aur aapko payment link milega. Ya NO likhiye aur doosra din chuniye.",
            "hi": "ऑनलाइन भुगतान के लिए बस YES लिखिए, मैं ऑर्डर प्रीपेड कर दूँगा और आपको पेमेंट लिंक मिलेगा। या NO लिखकर दूसरा दिन चुनिए।",
            "ta": "ஆன்லைனில் செலுத்த YES என்று அனுப்புங்கள், ஆர்டரை பிரீபெய்டாக மாற்றுகிறேன்; பணம் செலுத்தும் இணைப்பு வரும். அல்லது NO என்று அனுப்பி வேறு நாளைத் தேர்ந்தெடுங்கள்.",
        },
        "confirm_again": {
            "en": "Just to be sure: reply YES to book {date}, {slot}, or tell me a different day or slot.",
            "hinglish": "Pakka karne ke liye: {date}, {slot} book karne ke liye YES likhiye, ya koi aur din ya slot bataiye.",
            "hi": "पक्का करने के लिए: {date}, {slot} बुक करने के लिए YES लिखिए, या कोई और दिन या स्लॉट बताइए।",
            "ta": "உறுதிசெய்ய: {date}, {slot} பதிவு செய்ய YES என்று அனுப்புங்கள், அல்லது வேறு நாள் அல்லது நேரம் சொல்லுங்கள்.",
        },
        "confirm_address_again": {
            "en": "Is this your delivery address: {address}? Reply YES if so, or send the correct address.",
            "hinglish": "Kya yeh aapka delivery address hai: {address}? Haan toh YES likhiye, ya sahi address bhejiye.",
            "hi": "क्या यह आपका डिलीवरी पता है: {address}? हाँ तो YES लिखिए, या सही पता भेजिए।",
            "ta": "இது உங்கள் டெலிவரி முகவரியா: {address}? ஆம் என்றால் YES என்று அனுப்புங்கள், இல்லையென்றால் சரியான முகவரியை அனுப்புங்கள்.",
        },
        "confirm_new_address_again": {
            "en": "Reply YES to update your address to: {address}, or send the correct details.",
            "hinglish": "Address is par update karne ke liye YES likhiye: {address}, ya sahi details bhejiye.",
            "hi": "पता इस पर अपडेट करने के लिए YES लिखिए: {address}, या सही जानकारी भेजिए।",
            "ta": "முகவரியை இதற்கு மாற்ற YES என்று அனுப்புங்கள்: {address}, அல்லது சரியான விவரங்களை அனுப்புங்கள்.",
        },
        "propose_rto_again": {
            "en": "Reply YES if you want this order to go back to the seller, or tell me a day and slot to deliver again.",
            "hinglish": "Agar order seller ko wapas bhejna hai toh YES likhiye, ya dobara delivery ke liye din aur slot bataiye.",
            "hi": "अगर ऑर्डर विक्रेता को वापस भेजना है तो YES लिखिए, या दोबारा डिलीवरी के लिए दिन और स्लॉट बताइए।",
            "ta": "ஆர்டரை விற்பனையாளருக்கு திருப்பி அனுப்ப YES என்று அனுப்புங்கள், அல்லது மீண்டும் டெலிவரிக்கு நாள், நேரம் சொல்லுங்கள்.",
        },
        "offer_options_again": {
            "en": "Please choose: tell me a day and slot for another delivery, or say return.",
            "hinglish": "Kripya chuniye: dobara delivery ke liye din aur slot bataiye, ya likhiye return.",
            "hi": "कृपया चुनिए: दोबारा डिलीवरी के लिए दिन और स्लॉट बताइए, या लिखिए return।",
            "ta": "தேர்ந்தெடுங்கள்: மீண்டும் டெலிவரிக்கு நாள், நேரம் சொல்லுங்கள், அல்லது return என்று எழுதுங்கள்.",
        },
        "ask_when_again": {
            "en": "Please tell me one day and one slot: morning, afternoon or evening.",
            "hinglish": "Kripya ek din aur ek slot bataiye: subah, dopahar ya shaam.",
            "hi": "कृपया एक दिन और एक स्लॉट बताइए: सुबह, दोपहर या शाम।",
            "ta": "ஒரு நாள், ஒரு நேரம் சொல்லுங்கள்: காலை, மதியம் அல்லது மாலை.",
        },
        "ask_day_again": {
            "en": "Please tell me the day, for example tomorrow or Thursday (not Sunday).",
            "hinglish": "Kripya din bataiye, jaise kal ya Thursday (Sunday nahi).",
            "hi": "कृपया दिन बताइए, जैसे कल या गुरुवार (रविवार नहीं)।",
            "ta": "நாளைச் சொல்லுங்கள், உதாரணமாக நாளை அல்லது வியாழன் (ஞாயிறு இல்லை).",
        },
        "ask_slot_again": {
            "en": "Please pick one slot: morning, afternoon or evening.",
            "hinglish": "Kripya ek slot chuniye: subah, dopahar ya shaam.",
            "hi": "कृपया एक स्लॉट चुनिए: सुबह, दोपहर या शाम।",
            "ta": "ஒரு நேரத்தைத் தேர்ந்தெடுங்கள்: காலை, மதியம் அல்லது மாலை.",
        },
    }
)

from app.messages.answers import ANSWERS  # noqa: E402  (answers to questions about the order)

T.update(ANSWERS)

# The question a reply repeats, so it is asked in the shorter wording the second time in a row.
AGAIN_OF: Final[dict[str, str]] = {"confirm_from_time": "confirm"}


def again_key(key: str, last_key: str | None) -> str:
    """`key`, or its shorter "_again" wording when it is the same question asked right after itself."""
    base = AGAIN_OF.get(key, key)
    if last_key is not None and AGAIN_OF.get(last_key, last_key) == base and f"{base}_again" in T:
        return f"{base}_again"
    return key


START_WORDS: Final[dict[str, dict[str, str]]] = {
    "en": {"today": "today", "tomorrow": "tomorrow"},
    "hinglish": {"today": "aaj", "tomorrow": "kal"},
    "hi": {"today": "आज", "tomorrow": "कल"},
    "ta": {"today": "இன்று", "tomorrow": "நாளை"},
}


FIELD_WORDS: Final[dict[str, dict[str, str]]] = {
    "en": {"line1": "the full address", "house_number": "the house or flat number",
           "landmark": "a nearby landmark", "pincode": "the 6-digit pincode", "city": "the city"},
    "hinglish": {"line1": "poora address", "house_number": "ghar ya flat number",
                 "landmark": "paas ka landmark", "pincode": "6 digit ka pincode", "city": "shehar ka naam"},
    "hi": {"line1": "पूरा पता", "house_number": "घर या फ्लैट नंबर",
           "landmark": "पास का लैंडमार्क", "pincode": "6 अंकों का पिनकोड", "city": "शहर का नाम"},
    "ta": {"line1": "முழு முகவரி", "house_number": "வீடு அல்லது பிளாட் எண்",
           "landmark": "அருகிலுள்ள அடையாளம்", "pincode": "6 இலக்க பின்கோடு", "city": "நகரத்தின் பெயர்"},
}  # fmt: skip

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
    fields = {**fields, "start": START_WORDS[chosen][fields.get("start", "today")]}
    if "{slots}" in T[key][chosen]:  # "morning|afternoon" -> the customer's own words, comma separated
        fields = {
            **fields,
            "slots": ", ".join(
                SLOT_WORDS[chosen][x]
                for x in fields.get("slots", "morning|afternoon|evening").split("|")
                if x
            ),
        }
    if "slot" in fields and fields["slot"] in SLOT_WORDS["en"]:
        fields = {**fields, "slot": SLOT_WORDS[chosen][fields["slot"]]}
    if "missing" in fields:  # "pincode|landmark" -> the customer's own words for each field
        fields = {
            **fields,
            "missing": ", ".join(FIELD_WORDS[chosen][m] for m in fields["missing"].split("|") if m),
        }
    text = T[key][chosen].format(**fields)
    return f"{text} {STOP_HINT[chosen]}" if key.startswith("open_") else text
