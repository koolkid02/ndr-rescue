"""Turn "kal", "parso", "tomorrow", weekdays and written dates into a date, in IST.

Rules (hard rule 5): today to today+3, never a Sunday. Anything ambiguous, missing or
outside the window is "unknown" with a reason. Native-script words need a native speaker's check.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import regex

from app.agent.resolve.types import UNKNOWN, Unknown
from app.privacy.scripts import normalize

IST = ZoneInfo("Asia/Kolkata")
MAX_DAYS_AHEAD = 3


def today_ist(now: datetime | None = None) -> date:
    return (now or datetime.now(IST)).astimezone(IST).date()


@dataclass(frozen=True)
class DateResolution:
    value: date | Unknown
    rule_id: str
    reason: str  # "ok" or why it is unknown; never the customer's words


# word, kind, payload. `agglutinative` words may carry a suffix (Tamil, Telugu, Kannada).
_REL: list[tuple[str, int, bool]] = [
    # day after tomorrow first, so "tomorrow" inside it is not read separately
    (r"day\s+after\s+tomorrow|overmorrow|parso|parson|parsoon|परसों|परसो", 2, False),
    (r"நாளை\s?மறுநாள்|ఎల్లుండి|ನಾಡಿದ್ದು", 2, True),
    (r"tomorrow|tommorow|tomorow|tmrw|tmr|kal|कल", 1, False),
    (r"நாளை|రేపు|ನಾಳೆ", 1, True),
    (r"today|todays|aaj|आज", 0, False),
    (r"இன்று|ఈ\s?రోజు|ఇవాళ|ಇಂದು", 0, True),
]
_YESTERDAY = r"yesterday|நேற்று|నిన్న|ನಿನ್ನೆ|बीते\s+कल"
_WEEKDAYS: list[tuple[str, int]] = [
    (r"monday|mon|somvar|somvaar|सोमवार|திங்கள்|సోమవారం|ಸೋಮವಾರ", 0),
    (r"tuesday|tue|tues|mangalvar|mangalvaar|मंगलवार|செவ்வாய்|మంగళవారం|ಮಂಗಳವಾರ", 1),
    (r"wednesday|wed|budhvar|budhvaar|बुधवार|புதன்|బుధవారం|ಬುಧವಾರ", 2),
    (r"thursday|thu|thurs|guruvar|guruvaar|veervar|वीरवार|गुरुवार|வியாழன்|గురువారం|ಗುರುವಾರ", 3),
    (r"friday|fri|shukravar|shukrawar|शुक्रवार|வெள்ளி|శుక్రవారం|ಶುಕ್ರವಾರ", 4),
    (r"saturday|sat|shanivar|shaniwar|शनिवार|சனி|శనివారం|ಶನಿವಾರ", 5),
    (r"sunday|sun|ravivar|raviwar|itwar|रविवार|ஞாயிறு|ఆదివారం|ಭಾನುವಾರ", 6),
]
_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}  # fmt: skip
_MONTH_RX = (
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
)
_FAR = r"next\s+week|next\s+month|agle\s+(?:hafte|hafta|mahine|mahina)|अगले\s+(?:हफ्ते|महीने)"
_TIME_AFTER = r"(?!\s*(?:baje|bje|pm|am|hrs|hours|बजे|மணி))"

_PAST = regex.compile(
    r"(?<![\w])(?:tha|thi|the|gaya|gayi|aaya|aayi|hua|hui|was|were|था|थी|थे|गया|गई|आया|आई|हुआ|हुई)(?![\w])"
)
_REQUEST = regex.compile(
    r"(?<![\w])(?:bhej\w*|aana|aao|aaiye|aaie|aa\s+jao|aa\s+jaiye|dena|de\s+do|kar\s+do|karo|chahiye"
    r"|deliver|send|come|bring|please|pls|भेज\w*|आ\s+जाइए|आइए|आना|देना|दे\s+दो|कर\s+दो|चाहिए)(?![\w])"
)


def _compile(word: str, suffix_ok: bool) -> regex.Pattern[str]:
    tail = "" if suffix_ok else r"(?![\w])"
    return regex.compile(rf"(?<![\w])(?:{word}){tail}", regex.I)


_REL_C = [(_compile(w, a), n) for w, n, a in _REL]
_WD_C = [(_compile(w, True), n) for w, n in _WEEKDAYS]
_YESTERDAY_C = _compile(_YESTERDAY, True)
_FAR_C = _compile(_FAR, False)
_IN_DAYS = regex.compile(
    r"(?<![\w])(?:in|after)\s+(\d{1,2})\s+days?(?![\w])|(?<![\w])(\d{1,2})\s+(?:din|दिन)\s+(?:baad|बाद|mein|में)",
    regex.I,
)
_NUM_DATE = regex.compile(
    rf"(?<![\d/])(\d{{1,2}})\s*/\s*(\d{{1,2}})(?:\s*/\s*(\d{{2,4}}))?(?![\d/]){_TIME_AFTER}"
    rf"|(?<![\d\-])(\d{{1,2}})\s*-\s*(\d{{1,2}})\s*-\s*(\d{{2,4}})(?![\d\-])"
)
_DAY_MONTH = regex.compile(
    rf"(?<![\w])(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:of\s+)?({_MONTH_RX})(?![\w])", regex.I
)
_MONTH_DAY = regex.compile(rf"(?<![\w])({_MONTH_RX})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?![\w\d])", regex.I)


def _clause(text: str, start: int, end: int) -> str:
    lo = max((text.rfind(c, 0, start) for c in ",.;!?।\n"), default=-1) + 1
    hits = [i for c in ",.;!?।\n" if (i := text.find(c, end)) != -1]
    return text[lo : min(hits) if hits else len(text)]


def _blank(text: str, start: int, end: int) -> str:
    return text[:start] + " " * (end - start) + text[end:]


def _mk_date(today: date, day: int, month: int, year: int | None) -> date | None:
    try:
        if year is not None:
            return date(year + 2000 if year < 100 else year, month, day)
        d = date(today.year, month, day)
        if (today - d).days > 180:  # "2 January" said in late December means next year
            d = date(today.year + 1, month, day)
        return d
    except ValueError:
        return None  # not a real date: ignore it rather than guess


def resolve_date(text: str, today: date) -> DateResolution:
    """`today` is the IST date, passed in so tests are deterministic."""
    work = normalize(text).lower()
    dates: dict[date, str] = {}
    flags: list[tuple[str, str]] = []  # (rule_id, reason) when nothing concrete was found

    for m in list(_YESTERDAY_C.finditer(work))[::-1]:
        work = _blank(work, m.start(), m.end())  # explicit past: ignored

    for rx, offset in _REL_C:
        for m in list(rx.finditer(work)):
            word_is_kal = m.group().lower() in ("kal", "कल")
            if word_is_kal:
                clause = _clause(work, m.start(), m.end())
                if _PAST.search(clause) and not _REQUEST.search(clause):
                    flags.append(("DATE-REL-02", "ambiguous_kal"))  # "kal" is also yesterday
                    work = _blank(work, m.start(), m.end())
                    continue
            dates[today + timedelta(days=offset)] = "DATE-REL-01"
            work = _blank(work, m.start(), m.end())

    for m in list(_IN_DAYS.finditer(work)):
        n = int(m.group(1) or m.group(2))
        dates[today + timedelta(days=n)] = "DATE-IN-01"
        work = _blank(work, m.start(), m.end())

    for m in list(_NUM_DATE.finditer(work)):
        g = m.groups()
        day, month, year = (g[0], g[1], g[2]) if g[0] else (g[3], g[4], g[5])
        d = _mk_date(today, int(day), int(month), int(year) if year else None)
        if d:
            dates[d] = "DATE-NUM-01"
        work = _blank(work, m.start(), m.end())
    for m in list(_DAY_MONTH.finditer(work)):
        d = _mk_date(today, int(m.group(1)), _MONTHS[m.group(2)[:3].lower()], None)
        if d:
            dates[d] = "DATE-NUM-02"
        work = _blank(work, m.start(), m.end())
    for m in list(_MONTH_DAY.finditer(work)):
        d = _mk_date(today, int(m.group(2)), _MONTHS[m.group(1)[:3].lower()], None)
        if d:
            dates[d] = "DATE-NUM-02"
        work = _blank(work, m.start(), m.end())

    for rx, weekday in _WD_C:
        for m in list(rx.finditer(work)):
            if weekday == today.weekday():
                flags.append(("DATE-WD-02", "weekday_is_today"))  # today or next week? ask
            else:
                ahead = [today + timedelta(days=i) for i in range(1, MAX_DAYS_AHEAD + 1)]
                hit = next((d for d in ahead if d.weekday() == weekday), None)
                if hit:
                    dates[hit] = "DATE-WD-01"
                else:
                    flags.append(("DATE-WD-03", "out_of_window"))
            work = _blank(work, m.start(), m.end())

    if _FAR_C.search(work):
        flags.append(("DATE-FAR-01", "out_of_window"))

    if len(dates) > 1:
        return DateResolution(UNKNOWN, "DATE-MULTI-01", "multiple_dates")
    if dates:
        ((d, rule),) = dates.items()
        if d < today:
            return DateResolution(UNKNOWN, rule, "past")
        if d > today + timedelta(days=MAX_DAYS_AHEAD):
            return DateResolution(UNKNOWN, rule, "out_of_window")
        if d.weekday() == 6:
            return DateResolution(UNKNOWN, rule, "sunday")
        return DateResolution(d, rule, "ok")
    if flags:
        return DateResolution(UNKNOWN, flags[0][0], flags[0][1])
    return DateResolution(UNKNOWN, "DATE-NONE-01", "no_date")
