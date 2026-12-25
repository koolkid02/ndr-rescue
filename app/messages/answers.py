"""Answers to questions about the order, and the reply to "that is not how it happened".

Every sentence here is filled by code from the order or the TMS (see app/agent/answers.py). When we do not hold a
fact, the answer says so and offers a person: it never guesses. We never give out a driver's number. Nothing here
promises a refund, a discount or free delivery. Hindi and Tamil wording needs a native speaker's check.
"""

# ruff: noqa: E501
from __future__ import annotations

from typing import Final

ANSWERS: Final[dict[str, dict[str, str]]] = {
    "dispute": {
        "en": "I'm sorry for the confusion. The courier's record for this attempt says: {reason}. I'm not saying anyone is at fault.",
        "hinglish": "Confusion ke liye maaf kijiye. Is attempt ke liye courier ke record mein likha hai: {reason}. Main kisi ko galat nahi keh raha.",
        "hi": "भ्रम के लिए क्षमा करें। इस प्रयास के लिए कूरियर के रिकॉर्ड में लिखा है: {reason}। मैं किसी को दोषी नहीं ठहरा रहा।",
        "ta": "குழப்பத்திற்கு வருந்துகிறேன். இந்த முயற்சிக்கு கூரியரின் பதிவில்: {reason}. யாரையும் குறை சொல்லவில்லை.",
    },
    "info_address": {
        "en": "The address on this order is in {where}. Is that right? Reply YES, or NO to change it.",
        "hinglish": "Is order ka address {where} mein hai. Kya yeh sahi hai? YES likhiye, ya badalne ke liye NO.",
        "hi": "इस ऑर्डर का पता {where} में है। क्या यह सही है? YES लिखें, या बदलने के लिए NO।",
        "ta": "இந்த ஆர்டரின் முகவரி {where} பகுதியில் உள்ளது. இது சரியா? YES அல்லது மாற்ற NO என்று அனுப்புங்கள்.",
    },
    "info_when_came": {
        "en": "The courier's attempt was recorded on {when}.",
        "hinglish": "Courier ka attempt {when} ko record hua.",
        "hi": "कूरियर का प्रयास {when} को दर्ज हुआ।",
        "ta": "கூரியர் முயற்சி {when} அன்று பதிவானது.",
    },
    "info_why_failed": {
        "en": "The courier recorded this attempt as: {reason}.",
        "hinglish": "Courier ne is attempt ko aise record kiya: {reason}.",
        "hi": "कूरियर ने इस प्रयास को ऐसे दर्ज किया: {reason}।",
        "ta": "கூரியர் இந்த முயற்சியை இவ்வாறு பதிவு செய்தது: {reason}.",
    },
    "info_who_refused": {
        "en": "The courier recorded that the parcel was not accepted at the door. I can't tell who spoke to them.",
        "hinglish": "Courier ne record kiya ki parcel darwaze par liya nahi gaya. Mujhe nahi pata ki unse kisne baat ki.",
        "hi": "कूरियर ने दर्ज किया कि पार्सल दरवाज़े पर नहीं लिया गया। मुझे नहीं पता कि उनसे किसने बात की।",
        "ta": "பார்சல் வாசலில் ஏற்கப்படவில்லை என்று கூரியர் பதிவு செய்தது. அவர்களிடம் யார் பேசினார் என்று எனக்குத் தெரியாது.",
    },
    "info_who_refused_none": {
        "en": "No refusal is recorded on this order. The courier recorded this attempt as: {reason}.",
        "hinglish": "Is order par kisi inkaar ka record nahi hai. Courier ne is attempt ko aise record kiya: {reason}.",
        "hi": "इस ऑर्डर पर इनकार का कोई रिकॉर्ड नहीं है। कूरियर ने इस प्रयास को ऐसे दर्ज किया: {reason}।",
        "ta": "இந்த ஆர்டரில் மறுப்பு பதிவு எதுவும் இல்லை. கூரியர் இந்த முயற்சியை இவ்வாறு பதிவு செய்தது: {reason}.",
    },
    "info_what_ordered": {
        "en": "Your order has: {items}.",
        "hinglish": "Aapke order mein hai: {items}.",
        "hi": "आपके ऑर्डर में है: {items}।",
        "ta": "உங்கள் ஆர்டரில் உள்ளது: {items}.",
    },
    "info_how_much": {
        "en": "The amount to pay at the door is ₹{amount}.",
        "hinglish": "Darwaze par ₹{amount} dene hain.",
        "hi": "दरवाज़े पर ₹{amount} देने हैं।",
        "ta": "வாசலில் ₹{amount} செலுத்த வேண்டும்.",
    },
    "info_how_much_paid": {
        "en": "This order is already paid. There is nothing to pay at the door.",
        "hinglish": "Yeh order pehle se paid hai. Darwaze par kuch dena nahi hai.",
        "hi": "यह ऑर्डर पहले से भुगतान हो चुका है। दरवाज़े पर कुछ देना नहीं है।",
        "ta": "இந்த ஆர்டருக்கு ஏற்கனவே பணம் செலுத்தப்பட்டுள்ளது. வாசலில் எதுவும் செலுத்த வேண்டாம்.",
    },
    "info_where_is": {
        "en": "Your parcel is with the delivery team. The last attempt did not go through, and it is waiting for a new day. I don't have live tracking here.",
        "hinglish": "Aapka parcel delivery team ke paas hai. Pichla attempt poora nahi hua, aur woh naye din ka intezaar kar raha hai. Mere paas live tracking nahi hai.",
        "hi": "आपका पार्सल डिलीवरी टीम के पास है। पिछला प्रयास पूरा नहीं हुआ, और वह नए दिन का इंतज़ार कर रहा है। मेरे पास लाइव ट्रैकिंग नहीं है।",
        "ta": "உங்கள் பார்சல் டெலிவரி குழுவிடம் உள்ளது. கடைசி முயற்சி முடியவில்லை, புதிய நாளுக்காக காத்திருக்கிறது. என்னிடம் நேரடி கண்காணிப்பு இல்லை.",
    },
    "info_booked": {
        "en": "A re-attempt is booked for {date}, {slot}.",
        "hinglish": "Re-attempt {date}, {slot} ke liye book hai.",
        "hi": "री-अटेम्प्ट {date}, {slot} के लिए बुक है।",
        "ta": "மறு முயற்சி {date}, {slot} க்கு பதிவாகியுள்ளது.",
    },
    "info_not_booked": {
        "en": "No day is booked yet. Tell me a day and slot and I will arrange it once you confirm.",
        "hinglish": "Abhi koi din book nahi hai. Mujhe din aur slot bataiye, aapke confirm karne par main arrange kar dunga.",
        "hi": "अभी कोई दिन बुक नहीं है। मुझे दिन और स्लॉट बताइए, आपके पुष्टि करने पर मैं व्यवस्था कर दूँगा।",
        "ta": "இன்னும் எந்த நாளும் பதிவாகவில்லை. நாள் மற்றும் நேரம் சொல்லுங்கள், நீங்கள் உறுதிப்படுத்தியதும் ஏற்பாடு செய்கிறேன்.",
    },
    "info_unknown": {
        "en": "I don't have that detail here. If you'd like, a person from the delivery desk can check it: just say person.",
        "hinglish": "Mere paas yeh jaankari nahi hai. Chahein toh delivery desk ka koi insaan check kar sakta hai: bas person likhiye.",
        "hi": "मेरे पास यह जानकारी नहीं है। चाहें तो डिलीवरी डेस्क का कोई व्यक्ति जाँच सकता है: बस person लिखें।",
        "ta": "இந்த விவரம் என்னிடம் இல்லை. விரும்பினால் டெலிவரி மேசையிலிருந்து ஒருவர் சரிபார்க்கலாம்: person என்று எழுதுங்கள்.",
    },
    "info_driver": {
        "en": "I can't share a driver's number. A person from the delivery desk can help you: just say person.",
        "hinglish": "Main driver ka number share nahi kar sakta. Delivery desk ka koi insaan aapki madad kar sakta hai: bas person likhiye.",
        "hi": "मैं ड्राइवर का नंबर साझा नहीं कर सकता। डिलीवरी डेस्क का कोई व्यक्ति आपकी मदद कर सकता है: बस person लिखें।",
        "ta": "டிரைவரின் எண்ணை என்னால் பகிர முடியாது. டெலிவரி மேசையிலிருந்து ஒருவர் உதவலாம்: person என்று எழுதுங்கள்.",
    },
    "help_menu": {
        "en": "I can help you pick a new delivery day and slot, change your address, or arrange a return. If you'd like a person from the delivery desk, just say person.",
        "hinglish": "Main naya delivery din aur slot chunne, address badalne ya return arrange karne mein madad kar sakta hoon. Delivery desk ke insaan se baat karni ho toh person likhiye.",
        "hi": "मैं नया डिलीवरी दिन और स्लॉट चुनने, पता बदलने या रिटर्न की व्यवस्था में मदद कर सकता हूँ। डिलीवरी डेस्क के व्यक्ति से बात करनी हो तो person लिखें।",
        "ta": "புதிய டெலிவரி நாள் மற்றும் நேரம் தேர்வு செய்ய, முகவரி மாற்ற அல்லது திருப்பி அனுப்ப நான் உதவ முடியும். டெலிவரி மேசையிலிருந்து ஒருவருடன் பேச person என்று எழுதுங்கள்.",
    },
}

# What the courier recorded, in plain words, by NDR reason code. Neutral: it says what was logged, not who was at fault.
REASON_TEXT: Final[dict[str, dict[str, str]]] = {
    "CUSTOMER_NOT_REACHABLE": {
        "en": "customer not reachable at the time of the attempt",
        "hinglish": "attempt ke samay customer se sampark nahi ho paya",
        "hi": "प्रयास के समय ग्राहक से संपर्क नहीं हो सका",
        "ta": "முயற்சியின் போது வாடிக்கையாளரை தொடர்பு கொள்ள முடியவில்லை",
    },
    "ADDRESS_ISSUE": {
        "en": "address incomplete or not found",
        "hinglish": "address adhura tha ya mila nahi",
        "hi": "पता अधूरा था या मिला नहीं",
        "ta": "முகவரி முழுமையாக இல்லை அல்லது கிடைக்கவில்லை",
    },
    "COD_NOT_READY": {
        "en": "cash was not ready at the door",
        "hinglish": "darwaze par cash taiyar nahi tha",
        "hi": "दरवाज़े पर नकद तैयार नहीं था",
        "ta": "வாசலில் பணம் தயாராக இல்லை",
    },
    "CUSTOMER_REFUSED": {
        "en": "parcel not accepted at the door",
        "hinglish": "parcel darwaze par liya nahi gaya",
        "hi": "पार्सल दरवाज़े पर नहीं लिया गया",
        "ta": "பார்சல் வாசலில் ஏற்கப்படவில்லை",
    },
    "FUTURE_DELIVERY_REQUESTED": {
        "en": "a later delivery date was asked for",
        "hinglish": "baad ki delivery date maangi gayi thi",
        "hi": "बाद की डिलीवरी तारीख माँगी गई थी",
        "ta": "பிந்தைய டெலிவரி தேதி கேட்கப்பட்டது",
    },
}
REASON_OTHER: Final[dict[str, str]] = {
    "en": "delivery could not be completed",
    "hinglish": "delivery poori nahi ho payi",
    "hi": "डिलीवरी पूरी नहीं हो सकी",
    "ta": "டெலிவரி முடிக்க முடியவில்லை",
}

# Put in front of a sentence we are about to send again right after itself, so the same sentence is never sent
# twice in a row. Two leads, used in turn, so a third repeat is not the second one again.
REPEAT_LEAD: Final[dict[str, tuple[str, str]]] = {
    "en": ("To repeat: ", "Once more: "),
    "hinglish": ("Dobara bata raha hoon: ", "Ek baar phir: "),
    "hi": ("दोबारा बता रहा हूँ: ", "एक बार फिर: "),
    "ta": ("மீண்டும் சொல்கிறேன்: ", "இன்னொரு முறை: "),
}
