"""Known Indian cities, so a typed city can be pulled out of free text. Not exhaustive:
a city not on the list simply comes back as missing, which the agent then asks for."""

from __future__ import annotations

import regex

_CITIES: dict[str, str] = {
    "Bengaluru": r"bengaluru|bangalore|bengalooru|बेंगलुरु|बैंगलोर|பெங்களூரு|బెంగళూరు|ಬೆಂಗಳೂರು",
    "Mumbai": r"mumbai|bombay|मुंबई|மும்பை|ముంబై|ಮುಂಬೈ",
    "Delhi": r"new\s+delhi|delhi|दिल्ली|டெல்லி|ఢిల్లీ|ದೆಹಲಿ",
    "Chennai": r"chennai|madras|चेन्नई|சென்னை|చెన్నై|ಚೆನ್ನೈ",
    "Hyderabad": r"hyderabad|हैदराबाद|ஹைதராபாத்|హైదరాబాద్|ಹೈದರಾಬಾದ್",
    "Kolkata": r"kolkata|calcutta|कोलकाता|கொல்கத்தா|కోల్‌కతా|ಕೋಲ್ಕತ್ತಾ",
    "Pune": r"pune|poona|पुणे|புனே|పుణె|ಪುಣೆ",
    "Lucknow": r"lucknow|लखनऊ",
    "Patna": r"patna|पटना",
    "Jaipur": r"jaipur|जयपुर",
    "Coimbatore": r"coimbatore|कोयंबटूर|கோயம்புத்தூர்",
    "Ahmedabad": r"ahmedabad|अहमदाबाद",
    "Surat": r"surat|सूरत",
    "Nagpur": r"nagpur|नागपुर",
    "Indore": r"indore|इंदौर",
    "Bhopal": r"bhopal|भोपाल",
    "Chandigarh": r"chandigarh|चंडीगढ़",
    "Gurugram": r"gurugram|gurgaon|गुरुग्राम|गुड़गांव",
    "Noida": r"noida|नोएडा",
    "Kanpur": r"kanpur|कानपुर",
    "Kochi": r"kochi|cochin",
    "Thiruvananthapuram": r"thiruvananthapuram|trivandrum",
    "Visakhapatnam": r"visakhapatnam|vizag|విశాఖపట్నం",
    "Vijayawada": r"vijayawada|విజయవాడ",
    "Mysuru": r"mysuru|mysore|ಮೈಸೂರು",
    "Madurai": r"madurai|மதுரை",
}


def _alt(word: str) -> str:
    # Latin names need a right boundary; Dravidian-script names may carry a case suffix
    return word + (r"(?![\w])" if word.isascii() else "")


_COMPILED = [
    (name, regex.compile(r"(?<![\w])(?:" + "|".join(_alt(w) for w in pat.split("|")) + ")", regex.I))
    for name, pat in _CITIES.items()
]


def find_cities(text: str) -> list[tuple[str, int, int]]:
    """(canonical name, start, end) for every known city mentioned."""
    out = [(name, m.start(), m.end()) for name, rx in _COMPILED for m in rx.finditer(text)]
    return sorted(out, key=lambda c: c[1])
