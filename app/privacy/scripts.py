"""Digit and character normalisation, and language detection by script.

normalize() is strictly one character in, one character out, so offsets found on the
normalised text are valid on the original text.
"""

from __future__ import annotations

import unicodedata
from typing import Literal

import regex

Lang = Literal["en", "hinglish", "hi", "ta", "te", "kn", "unknown"]

_BLANKS = {0x200B, 0x2060, 0xFEFF, 0x00AD}  # zero-width and soft hyphen: read as a space
_FULLWIDTH = {"＠": "@", "．": "."}


def normalize(text: str) -> str:
    out: list[str] = []
    for ch in text:
        if ord(ch) in _BLANKS:
            out.append(" ")
        elif ch in _FULLWIDTH:
            out.append(_FULLWIDTH[ch])
        elif ord(ch) > 127 and unicodedata.category(ch) == "Nd":
            out.append(str(unicodedata.digit(ch)))
        else:
            out.append(ch)
    return "".join(out)


_SCRIPTS: dict[str, tuple[int, int]] = {
    "hi": (0x0900, 0x097F),
    "ta": (0x0B80, 0x0BFF),
    "te": (0x0C00, 0x0C7F),
    "kn": (0x0C80, 0x0CFF),
}

# Romanised Hindi words that are not also common English words.
_HINGLISH = frozenset(
    """hai hain nahi nahin kal parso aaj ghar bhej bhejna bhejo bhej karo kar band mat kyun
    ka ki ke ko mein pe par haan theek sahi galat paas subah dopahar shaam raat mujhe mera
    meri aap tum chahiye abhi baad wala wali naam dena denge denge bhi toh lekin aur nahi
    pehle phir hoga hogi tha thi kaun kaise kitna bhai bhaiya yaar ji
    kisne kisko kisi kab kahan kidhar kya kyu kyon kitne tak aayega aaega aayegi milega milegi mila
    mana inkaar kiya kiye hua hui hue bheja bheje saman samaan paisa paise batao bataiye bataye dijiye
    dijie aaya aaye aayi
    gaye gaya pahuncha pahunch wapas diya lena padega padegi jayega jayegi""".split()
)


def detect_language(text: str) -> Lang:
    counts = {lang: 0 for lang in _SCRIPTS}
    latin = 0
    for ch in text:
        o = ord(ch)
        for lang, (lo, hi) in _SCRIPTS.items():
            if lo <= o <= hi and ch.isalpha():
                counts[lang] += 1
                break
        else:
            if ch.isascii() and ch.isalpha():
                latin += 1
    top = max(counts, key=lambda k: counts[k])
    if counts[top] > 0:
        rivals = sorted(counts.values(), reverse=True)
        if rivals[1] * 2 >= rivals[0]:  # two Indic scripts, no clear winner
            return "unknown"
        return top  # type: ignore[return-value]
    words = regex.findall(r"[A-Za-z]+", text.lower())
    if len(words) < 2:
        return "unknown"  # "STOP", "ok", "yes": a single word says nothing about language
    return "hinglish" if any(w in _HINGLISH for w in words) else "en"
