"""Hello, "who are you", "are you a bot", "is this a scam": fixed replies.

Local patterns in English, Hinglish, Hindi and Tamil. Precedence when a message holds several: scam, bot,
who, hello. A bare greeting counts only when it is the whole message.
Hindi and Tamil wording needs a native speaker's check.
"""

from __future__ import annotations

from typing import Literal

import regex

from app.privacy.scripts import normalize

Smalltalk = Literal["none", "hello", "who", "bot", "scam"]

# Tamil words run on with suffixes and vowel signs are not \w, so a word is closed explicitly: "இது என்ன" (what
# is this) is not the start of "இது என்னுடையது" (this is mine).
_TA_END = r"(?![\u0B80-\u0BFF])"

_SCAM = regex.compile(
    r"(?<![\w])(?:scam|scammer|fraud|fake|spam|phishing|legit|genuine|real\s+or\s+fake|can\s+i\s+trust|dhokha"
    r"|thagi|nakli|asli\s+hai|sach\s+hai|bharosa)(?![\w])"
    r"|धोखा|फ्रॉड|स्कैम|नकली|असली\s+है|सच\s+है|भरोसा|ठग"
    r"|மோசடி|போலி|ஏமாற்று|ஸ்கேம்|ஃபிராட்"
    rf"|(?:உண்மையா|நம்பலாமா){_TA_END}",  # "உண்மையா" must not be the start of "உண்மையான" (real)
    regex.I,
)
_BOT = regex.compile(
    r"(?<![\w])(?:are\s+you\s+(?:a\s+|an\s+)?(?:bot|robot|human|real|person|ai|machine|automated|man|woman)"
    r"|is\s+this\s+(?:a\s+)?(?:bot|robot|human|automated)|talking\s+to\s+(?:a\s+)?(?:bot|human|person|machine)"
    r"|real\s+person|(?:bot|robot|insaan|machine)\s+ho|kya\s+aap\s+(?:bot|robot|insaan|machine)"
    r"|insaan\s+ho)(?![\w])"
    r"|क्या\s+(?:आप|तुम)\s+(?:बॉट|रोबोट|इंसान|मशीन|असली)|(?:बॉट|रोबोट|इंसान|मशीन)\s+(?:हैं|हो)"
    rf"|(?:ரோபோவா|மனிதரா|போட்டா){_TA_END}|நீங்கள்\s+(?:ரோபோ|மனிதர்|போட்){_TA_END}",
    regex.I,
)
_WHO = regex.compile(
    r"(?<![\w])(?:who\s+(?:are|is|r)\s+(?:you|u|this)|who\s+am\s+i\s+(?:talking|speaking)|what\s+is\s+this"
    r"|which\s+company|where\s+are\s+you\s+(?:calling|from|messaging)|why\s+are\s+you\s+(?:messaging|texting)"
    r"|(?:aap|tum|ap)\s+kaun|kaun\s+(?:ho|bol|hai)|yeh\s+kya\s+hai|ye\s+kya\s+hai|kis\s+company|kahan\s+se)(?![\w])"
    r"|आप\s+कौन|तुम\s+कौन|कौन\s+(?:हो|बोल|है)|ये\s+क्या\s+है|यह\s+क्या\s+है|कौन\s+सी\s+कंपनी|कहाँ\s+से"
    rf"|நீங்கள்\s+யார்|நீ\s+யார்|யார்\s+(?:பேசு|இது)|எந்த\s+நிறுவனம்|இது\s+என்ன{_TA_END}",
    regex.I,
)
_HELLO = regex.compile(
    r"^\W*(?:(?:hi+|hello+|hey+|hii+|hlo|namaste|namaskar|namaskaram|vanakkam|good\s+(?:morning|afternoon|evening)"
    r"|ram\s+ram|नमस्ते|नमस्कार|हेलो|हैलो|हाय|வணக்கம்|ஹலோ|ஹாய்)(?:\s+(?:ji|sir|madam|mam|there|bhai))?\W*)+$",
    regex.I,
)


def detect_smalltalk(text: str) -> tuple[Smalltalk, str]:
    flat = normalize(text).strip()
    if _SCAM.search(flat):
        return "scam", "TALK-SCAM-01"
    if _BOT.search(flat):
        return "bot", "TALK-BOT-01"
    if _WHO.search(flat):
        return "who", "TALK-WHO-01"
    if _HELLO.match(flat):
        return "hello", "TALK-HELLO-01"
    return "none", "TALK-NONE-01"
