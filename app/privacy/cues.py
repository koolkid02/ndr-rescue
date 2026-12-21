"""Cue-word span finders for names, addresses and landmarks (deterministic, no model).

Pure functions over text. The masker uses them now; entity resolution reuses the landmark
finder in Step 2. Native-script cue words are written from general knowledge and every
non-English list needs a native speaker's check before it is trusted.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import regex


@dataclass(frozen=True)
class CueSpan:
    start: int
    end: int
    rule_id: str


@dataclass(frozen=True)
class _Tok:
    start: int
    end: int
    text: str
    brk: bool  # a clause break (comma, full stop, newline...) follows this token


_EDGE = ".,;:!?()\"'“”‘’।[]"


def _tokens(text: str) -> list[_Tok]:
    toks: list[_Tok] = []
    for m in regex.finditer(r"\S+", text):
        raw = m.group()
        core = raw.lstrip(_EDGE)
        lead = len(raw) - len(core)
        stripped = core.rstrip(_EDGE)
        trail = len(core) - len(stripped)
        if not stripped:
            if toks:
                toks[-1] = replace(toks[-1], brk=True)
            continue
        toks.append(_Tok(m.start() + lead, m.end() - trail, stripped, trail > 0))
    for i in range(len(toks) - 1):
        if "\n" in text[toks[i].end : toks[i + 1].start]:
            toks[i] = replace(toks[i], brk=True)
    return toks


# Words that end a captured phrase: function words, "wrong"/"address" words, pincode cues.
_STOPS = frozenset(
    """is was are the a an and or not on at in of to for please pls pin pincode pin-code code
    name hai hain tha thi ka ki ke ko ne se me mein main par pe aur nahi nahin galat wrong
    address add yes no ok ji
    will be would can has have had wants want bol bola bolna raha rahi rahe hoon hun hu ho hoga
    hogi aayega aayegi aaya aayi lega legi rehta rehti rahega rahegi home ghar
    है हैं था थी का की के को ने से में पर और नहीं गलत पता पिन पिनकोड
    ஆகும் என்று இல்லை தவறு முகவரி பின்கோடு பின்
    ఉంది అని లేదు తప్పు చిరునామా పిన్
    ಆಗಿದೆ ಎಂದು ಇಲ್ಲ ತಪ್ಪು ವಿಳಾಸ ಪಿನ್""".split()
)
_FILLER = frozenset({"is", "hai", "है", "h"})


def _pin_like(text: str) -> bool:
    return text.isdigit() and len(text) in (5, 6)


def _first_at_or_after(toks: list[_Tok], pos: int) -> int:
    for i, t in enumerate(toks):
        if t.start >= pos:
            return i
    return len(toks)


def _last_before(toks: list[_Tok], pos: int) -> int:
    for i in range(len(toks) - 1, -1, -1):
        if toks[i].end <= pos:
            return i
    return -1


def _take_after(toks: list[_Tok], i: int, n: int) -> list[int]:
    out: list[int] = []
    while i < len(toks) and len(out) < n:
        t = toks[i]
        if t.text.lower() in _STOPS or _pin_like(t.text):
            break
        out.append(i)
        if t.brk:
            break
        i += 1
    return out


def _take_before(toks: list[_Tok], i: int, n: int) -> list[int]:
    out: list[int] = []
    if i < 0 or toks[i].brk:
        return out
    while i >= 0 and len(out) < n:
        t = toks[i]
        if t.text.lower() in _STOPS or _pin_like(t.text):
            break
        out.append(i)
        if i > 0 and toks[i - 1].brk:
            break
        i -= 1
    return out[::-1]


def _span(toks: list[_Tok], idxs: list[int], rule_id: str) -> CueSpan:
    return CueSpan(toks[idxs[0]].start, toks[idxs[-1]].end, rule_id)


# ---------------------------------------------------------------- landmarks

_LM_PREFIX = regex.compile(
    r"(?<![\w])(?:landmark|near(?:by)?|opposite|opp|behind|beside|next\s+to|close\s+to)(?![\w])",
    regex.I,
)
_LM_POSTFIX = regex.compile(
    r"(?<![\w])(?:ke\s+(?:paas|pass|saamne|samne|peeche|pichhe|bagal|baju|nazdeek)"
    r"|के\s+(?:पास|सामने|पीछे|बगल|नज़दीक)"
    r"|அருகில்|பக்கத்தில்|எதிரில்|எதிரே|பின்புறம்"
    r"|దగ్గర|పక్కన|ఎదురుగా|సమీపంలో"
    r"|ಹತ್ತಿರದ|ಹತ್ತಿರ|ಪಕ್ಕದಲ್ಲಿ|ಎದುರು|ಸಮೀಪ)(?![\w])",
    regex.I,
)


@dataclass(frozen=True)
class Landmark:
    name: CueSpan  # the landmark's own words
    cue_start: int  # the cue word ("near", "ke paas") so a caller can cut both out
    cue_end: int


def find_landmarks(text: str) -> list[Landmark]:
    toks = _tokens(text)
    out: list[Landmark] = []
    for m in _LM_PREFIX.finditer(text):
        idxs = _take_after(toks, _first_at_or_after(toks, m.end()), 4)
        if idxs:
            out.append(Landmark(_span(toks, idxs, "LM-PREFIX-01"), m.start(), m.end()))
    for m in _LM_POSTFIX.finditer(text):
        idxs = _take_before(toks, _last_before(toks, m.start()), 4)
        if idxs:
            out.append(Landmark(_span(toks, idxs, "LM-POSTFIX-01"), m.start(), m.end()))
    return sorted(out, key=lambda lm: lm.name.start)


def find_landmark_spans(text: str) -> list[CueSpan]:
    """Spans of the landmark name only; the cue word itself is left in place."""
    return [lm.name for lm in find_landmarks(text)]


# ---------------------------------------------------------------- addresses

_ADDR_PREFIX = regex.compile(
    r"(?<![\w])(?:flat|house|h\.?\s?no\.?|hno|plot|door\s?no\.?|d\.?\s?no\.?|sector|block|blk"
    r"|lane|floor|ward|room|bldg|building|tower|wing|phase|stage"
    r"|फ्लैट|मकान|प्लॉट|सेक्टर|ब्लॉक|गली|कमरा"
    r"|ஃப்ளாட்|ப்ளாட்|பிளாட்|வீட்டு\s?எண்|கதவு\s?எண்"
    r"|సెక్టర్|ఫ్లాట్|ప్లాట్|ఇంటి\s?నంబర్|ఇంటి\s?నెం"
    r"|ಸೆಕ್ಟರ್|ಫ್ಲಾಟ್|ಪ್ಲಾಟ್|ಮನೆ\s?ಸಂಖ್ಯೆ|ಮನೆ\s?ನಂ)(?![\w])",
    regex.I,
)
_ADDR_SUFFIX = regex.compile(
    r"(?<![\w])(?:street|road|rd|nagar|colony|apartments?|apts|society|residency|enclave"
    r"|layout|extension|marg|chowk|bazaar|towers|heights|villas?|complex|cross|floor"
    r"|lines|salai|path|vihar|gali|stage|phase"
    r"|नगर|कॉलोनी|अपार्टमेंट|सोसाइटी|रोड|मार्ग|चौक|बाज़ार"
    r"|தெரு|நகர்|காலனி|சாலை"
    r"|నగర్|కాలనీ|రోడ్|వీధి"
    r"|ನಗರ|ಕಾಲೋನಿ|ರಸ್ತೆ|ಬಡಾವಣೆ)(?![\w])",
    regex.I,
)
# "4th Main" is an address; the Hindi word "main" (I) is not
_ADDR_NUMBERED_MAIN = regex.compile(r"(?<![\w])\d+(?:st|nd|rd|th)?\s+main(?![\w])", regex.I)
_ADDR_GLUED = regex.compile(r"(?<![\w])\w+(?:nagar|nagara|puram|palli|halli|palya|pura)(?![\w])", regex.I)
_BARE_HOUSE_NO = regex.compile(r"\d{1,4}[A-Za-z]?(?:/\d{1,4})?")
# "No 7", "No. 7", "No.7": a very common way to write a house number
_ADDR_NO = regex.compile(r"(?<![\w])no\.?\s*\d{1,4}[A-Za-z]?(?:/\d{1,4})?(?![\w])", regex.I)
_ADDR_CODE = regex.compile(r"(?<![\w])[A-Za-z]{1,2}[-/]\d{1,4}[A-Za-z]?(?![\w])")
_NUMBER_WORDS = frozenset({"no", "number", "nbr", "num", "#", "नंबर", "नं", "எண்", "నంబర్", "ಸಂಖ್ಯೆ"})


def _numberish(t: _Tok) -> bool:
    if _pin_like(t.text):
        return False
    low = t.text.lower().rstrip(".")
    return (
        any(c.isdigit() for c in t.text)
        or low in _NUMBER_WORDS
        or (len(t.text) == 1 and t.text.isalpha() and t.text.isupper())
    )


def find_address_spans(text: str) -> list[CueSpan]:
    """Spans of house, building, street and locality phrases (cue word included)."""
    toks = _tokens(text)
    out: list[CueSpan] = []
    for m in _ADDR_PREFIX.finditer(text):
        end = m.end()
        i = _first_at_or_after(toks, m.end())
        taken = 0
        while i < len(toks) and taken < 3 and _numberish(toks[i]):
            end = toks[i].end
            taken += 1
            if toks[i].brk:
                break
            i += 1
        out.append(CueSpan(m.start(), end, "ADDR-PREFIX-01"))
    for m in _ADDR_SUFFIX.finditer(text):
        idxs = _take_before(toks, _last_before(toks, m.start()), 2)
        start = toks[idxs[0]].start if idxs else m.start()
        first = (idxs[0] if idxs else _first_at_or_after(toks, m.start())) - 1
        # a bare house number opening the clause before the phrase: "108, Civil Lines"
        if (
            0 <= first < len(toks)
            and _BARE_HOUSE_NO.fullmatch(toks[first].text)
            and not _pin_like(toks[first].text)
            and (first == 0 or toks[first - 1].brk)
        ):
            start = toks[first].start
        out.append(CueSpan(start, m.end(), "ADDR-SUFFIX-01"))
    for m in _ADDR_NUMBERED_MAIN.finditer(text):
        out.append(CueSpan(m.start(), m.end(), "ADDR-SUFFIX-03"))
    for m in _ADDR_GLUED.finditer(text):
        out.append(CueSpan(m.start(), m.end(), "ADDR-SUFFIX-02"))
    for m in _ADDR_NO.finditer(text):
        out.append(CueSpan(m.start(), m.end(), "ADDR-PREFIX-02"))
    for m in _ADDR_CODE.finditer(text):
        out.append(CueSpan(m.start(), m.end(), "ADDR-CODE-01"))
    return out


_HOUSE_CUE = regex.compile(
    r"(?<![\w])(?:flat|house|h\.?\s?no\.?|hno|plot|door\s?no\.?|d\.?\s?no\.?|room"
    r"|फ्लैट|मकान|प्लॉट|कमरा"
    r"|ஃப்ளாட்|ப்ளாட்|பிளாட்|வீட்டு\s?எண்|கதவு\s?எண்"
    r"|ఫ్లాట్|ప్లాట్|ఇంటి\s?నంబర్|ఇంటి\s?నెం"
    r"|ಫ್ಲಾಟ್|ಪ್ಲಾಟ್|ಮನೆ\s?ಸಂಖ್ಯೆ|ಮನೆ\s?ನಂ)(?![\w])",
    regex.I,
)


def has_house_number(text: str) -> bool:
    """True if the text carries a house, flat or plot number (not just "Sector 21")."""
    if _ADDR_CODE.search(text) or _ADDR_NO.search(text):
        return True
    toks = _tokens(text)
    for m in _HOUSE_CUE.finditer(text):
        i = _first_at_or_after(toks, m.end())
        while i < len(toks) and toks[i].text.lower().rstrip(".") in _NUMBER_WORDS:
            i += 1
        if i < len(toks) and any(c.isdigit() for c in toks[i].text) and not _pin_like(toks[i].text):
            return True
    return any(
        _BARE_HOUSE_NO.fullmatch(t.text) and not _pin_like(t.text) and (i == 0 or toks[i - 1].brk)
        for i, t in enumerate(toks)
    )


# ---------------------------------------------------------------- names

_REL_EN = (
    r"wife|husband|brother|sister|father|mother|son|daughter|friend|neighbou?r"
    r"|colleague|uncle|aunt|boss|cousin"
)
_REL_HG = (
    r"(?:meri\s+(?:wife|biwi|patni|behen|bahan|maa|mummy|beti|dost|saheli|bhabhi)"
    r"|mere\s+(?:pati|husband|bhai|papa|pitaji|beta|dost|padosi|chacha|mama|uncle|boss|bhaiya))"
)

# (rule id, strong?, pattern). A strong cue masks whatever follows; a weak cue only a
# capitalised word, so "I am travelling" is left alone.
_NAME_CUES: list[tuple[str, bool, regex.Pattern[str]]] = [
    (
        "NAME-CUE-EN-01",
        True,
        regex.compile(
            rf"(?<![\w])(?:name|named|naam|nam|my\s+(?:{_REL_EN})(?:['’]s)?|{_REL_HG})(?![\w])", regex.I
        ),
    ),
    (
        "NAME-CUE-EN-02",
        False,
        regex.compile(r"(?<![\w])(?:i\s+am|i['’]m|this\s+is|ask\s+for|speak\s+to)(?![\w])", regex.I),
    ),
    (
        "NAME-CUE-HI-01",
        True,
        regex.compile(
            r"(?<![\w])(?:नाम|मेरी\s+(?:पत्नी|बीवी|बहन|माँ|मां|बेटी|दोस्त|भाभी)"
            r"|मेरे\s+(?:पति|भाई|पिता|पापा|बेटे|दोस्त|पड़ोसी|चाचा|मामा|भैया))(?![\w])"
        ),
    ),
    (
        "NAME-CUE-TA-01",
        True,
        regex.compile(
            r"(?<![\w])(?:பெயர்|என்\s+(?:மனைவி|கணவர்|சகோதரர்|சகோதரி|தந்தை|தாய்|மகன்|மகள்|நண்பர்"
            r"|அண்டை\s?வீட்டார்|அப்பா|அம்மா|அண்ணன்|தம்பி|அக்கா|தங்கை))(?![\w])"
        ),
    ),
    (
        "NAME-CUE-TE-01",
        True,
        regex.compile(
            r"(?<![\w])(?:పేరు|నా\s+(?:భార్య|భర్త|అన్న|అక్క|తమ్ముడు|చెల్లి|తండ్రి|తల్లి|కొడుకు"
            r"|కూతురు|స్నేహితుడు|పొరుగువారు|నాన్న|అమ్మ))(?![\w])"
        ),
    ),
    (
        "NAME-CUE-KN-01",
        True,
        regex.compile(
            r"(?<![\w])(?:ಹೆಸರು|ನನ್ನ\s+(?:ಹೆಂಡತಿ|ಪತಿ|ಗಂಡ|ಅಣ್ಣ|ಅಕ್ಕ|ತಮ್ಮ|ತಂಗಿ|ತಂದೆ|ತಾಯಿ|ಮಗ|ಮಗಳು"
            r"|ಸ್ನೇಹಿತ|ನೆರೆಹೊರೆಯವರು|ಅಪ್ಪ|ಅಮ್ಮ))(?![\w])"
        ),
    ),
]


def find_name_cue_spans(text: str) -> list[CueSpan]:
    """Spans of a person's name that follows a cue such as "my wife" or "mera naam"."""
    toks = _tokens(text)
    out: list[CueSpan] = []
    for rule_id, strong, pattern in _NAME_CUES:
        for m in pattern.finditer(text):
            i = _first_at_or_after(toks, m.end())
            if i < len(toks) and toks[i].text.lower() in _FILLER:
                i += 1
            idxs = _take_after(toks, i, 2)
            if not strong:
                idxs = [j for j in idxs if toks[j].text[0].isupper()]
                if idxs and idxs != list(range(idxs[0], idxs[0] + len(idxs))):
                    idxs = idxs[:1]
            if idxs:
                out.append(_span(toks, idxs, rule_id))
    return out
