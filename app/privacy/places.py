# ruff: noqa: E501
"""Indian cities and common localities, found locally (no model), plus names given as a hand-over.

A place typed without a cue word ("Koramangala", "Dehli") is exactly what a cue-based masker misses, so
this is a list lookup: exact words, multi-word places, and a fuzzy match for words of five letters or
more so a typo still masks. A fuzzy hit is "uncertain": it is masked and the message goes to no model.

The list is general knowledge, not exhaustive: a place that is not in it is still unmasked, which is why
the model never sees customer text in an address case or when an address is detected (see model_gate).
Native-script entries are for the largest cities only and need a native speaker's check.
"""

from __future__ import annotations

import regex

from app.privacy.cues import CueSpan, _tokens

_CITIES = """
mumbai bombay delhi dilli bengaluru bangalore bengalooru chennai madras kolkata calcutta hyderabad
secunderabad pune poona ahmedabad surat jaipur lucknow kanpur nagpur indore bhopal patna vadodara baroda
ghaziabad ludhiana agra nashik faridabad meerut rajkot varanasi benares srinagar aurangabad dhanbad
amritsar allahabad prayagraj ranchi howrah coimbatore jabalpur gwalior vijayawada jodhpur madurai raipur
guwahati chandigarh solapur hubli hubballi dharwad mysore mysuru tiruchirappalli trichy bareilly
moradabad gurgaon gurugram aligarh jalandhar bhubaneswar salem warangal guntur bhiwandi saharanpur
gorakhpur bikaner amravati noida jamshedpur bhilai cuttack firozabad kochi cochin nellore bhavnagar
dehradun durgapur asansol rourkela nanded kolhapur ajmer akola gulbarga kalaburagi jamnagar ujjain loni
siliguri jhansi ulhasnagar jammu sangli mangalore mangaluru erode belgaum belagavi tirunelveli
jalgaon udaipur maheshtala davanagere kozhikode calicut kurnool rajahmundry bokaro bellary ballari
patiala gopalpur agartala bhagalpur muzaffarnagar bhatpara panihati latur dhule tirupati tirupur
thiruvananthapuram trivandrum thrissur alappuzha kollam palakkad vellore thanjavur tuticorin thoothukudi
nagercoil kanyakumari hosur karur dindigul puducherry pondicherry panaji margao shimla manali gangtok
imphal shillong aizawl kohima itanagar dispur silchar dibrugarh jorhat panipat karnal ambala rohtak hisar
sonipat bahadurgarh rewari alwar bharatpur sikar bhilwara sirsa moga bathinda mohali panchkula
haridwar rishikesh roorkee haldwani nainital mathura vrindavan ayodhya faizabad sultanpur raebareli
unnao sitapur hardoi bahraich gonda azamgarh jaunpur mirzapur ballia deoria muzaffarpur darbhanga
purnia arrah begusarai katihar chhapra sasaram hajipur bettiah satna rewa damoh chhindwara
khandwa burhanpur ratlam mandsaur neemuch dewas bilaspur korba raigarh durg jagdalpur sambalpur
balasore berhampur baripada anand nadiad bharuch navsari valsad vapi porbandar junagadh amreli palanpur
mehsana gandhinagar morbi gandhidham bhuj thane kalyan dombivli vasai virar panvel navi mumbai
pimpri chinchwad satara ratnagiri sindhudurg beed latur osmanabad parbhani jalna yavatmal wardha
chandrapur gondia bhandara nizamabad karimnagar khammam adilabad mahbubnagar nalgonda ongole eluru
kakinada visakhapatnam vizag vizianagaram srikakulam anantapur kadapa chittoor machilipatnam tenali
tumkur tumakuru hassan shimoga shivamogga mandya udupi bidar raichur bijapur vijayapura chitradurga
""".split()

_LOCALITIES = """
koramangala whitefield indiranagar jayanagar marathahalli yelahanka hebbal malleshwaram rajajinagar
electronic hsr bellandur sarjapur kengeri banashankari basavanagudi btm bannerghatta bommanahalli
andheri bandra borivali kandivali malad goregaon powai dadar worli colaba chembur ghatkopar mulund
vikhroli kurla sion juhu versova lokhandwala santacruz vile parle bhandup dahisar mira bhayandar
connaught saket dwarka rohini janakpuri pitampura lajpat vasant kunj karol bagh chandni chowk
paharganj nehru greater kailash hauz khas mayur vihar laxmi nagar shahdara okhla jasola
kothrud hinjewadi baner aundh wakad viman hadapsar kharadi magarpatta koregaon bund yerwada
swargate katraj pashan shivajinagar deccan camp vishrantwadi nigdi akurdi
gachibowli madhapur hitech kukatpally banjara jubilee ameerpet begumpet kondapur miyapur dilsukhnagar
secunderabad uppal nampally charminar tolichowki
anna nagar adyar velachery tambaram guindy mylapore tnagar nungambakkam porur ambattur avadi
perungudi thoraipakkam sholinganallur medavakkam chromepet pallavaram kodambakkam saidapet
salt lake newtown ballygunge behala garia dumdum jadavpur tollygunge
gomti hazratganj aliganj indira mahanagar jankipuram alambagh chowk
rajendra nagar kankarbagh patliputra danapur phulwari
vaishali mansarovar malviya vidhyadhar bapu tonk
gandhipuram peelamedu saravanampatti singanallur ukkadam race course rs puram
""".split()

# Two-word places are matched as a pair of neighbouring words; these are the pairs.
_PAIRS = {
    ("navi", "mumbai"), ("new", "delhi"), ("old", "delhi"), ("salt", "lake"), ("anna", "nagar"),
    ("race", "course"), ("rs", "puram"), ("jp", "nagar"), ("hsr", "layout"), ("btm", "layout"),
    ("banjara", "hills"), ("jubilee", "hills"), ("vasant", "kunj"), ("karol", "bagh"),
    ("lajpat", "nagar"), ("laxmi", "nagar"), ("mayur", "vihar"), ("hauz", "khas"), ("chandni", "chowk"),
    ("connaught", "place"), ("viman", "nagar"), ("camp", "pune"), ("koregaon", "park"),
    ("electronic", "city"), ("malviya", "nagar"), ("rajendra", "nagar"), ("greater", "noida"),
    ("greater", "kailash"), ("vile", "parle"), ("t", "nagar"), ("mira", "road"),
}  # fmt: skip

# Generic words that are in the lists above only as the first half of a pair: alone they are not places.
_NOT_ALONE = frozenset(
    """electronic nehru greater salt anna indira new old race camp hsr btm rs lb mira vasant lajpat
    laxmi mayur hauz chandni connaught viman malviya rajendra jubilee banjara vile t nagar lake bagh kunj khas vihar parle puram navi chowk kailash hills
    city place road park layout bund mahanagar bapu hitech sion""".split()
)

# Native-script names of the biggest cities (Hindi, Tamil, Telugu, Kannada).
_NATIVE = """
दिल्ली मुंबई बेंगलुरु बैंगलोर चेन्नई कोलकाता हैदराबाद पुणे अहमदाबाद जयपुर लखनऊ पटना नोएडा गुड़गांव
இந்திய சென்னை மதுரை கோயம்புத்தூர் திருச்சி சேலம் பெங்களூரு மும்பை டெல்லி
హైదరాబాద్ విజయవాడ విశాఖపట్నం బెంగళూరు చెన్నై ముంబై
ಬೆಂಗಳೂರು ಮೈಸೂರು ಮಂಗಳೂರು ಹುಬ್ಬಳ್ಳಿ ಹೈದರಾಬಾದ್ ಚೆನ್ನೈ
""".split()
_NATIVE = [w for w in _NATIVE if w != "இந்திய"]  # "Indian": not a place

_PLACES = frozenset(_CITIES) | frozenset(_LOCALITIES)
_WORDS = (_PLACES - _NOT_ALONE) | frozenset(_NATIVE)

# Ordinary words a typo-match must never turn into a place. Fuzzy matching only looks at five-letter-plus
# words that are not here, so the list holds the near neighbours of place names that people actually write.
_COMMON = frozenset(
    """there where three theirs these those other order today tomorrow monday sunday friday saturday
    thursday tuesday wednesday morning evening evenings afternoon night noon delivery deliver delivered
    parcel package courier address pincode phone number house floor building street road lane colony
    please thanks thank sorry later after before again never always about would could should which what
    while since until until their hello hindi tamil english telugu kannada bangla great agree again
    pay paid payment online prepaid cash refund return cancel cancelled change changed confirm confirmed
    wrong right again slot slots reschedule schedule scheduled booked booking attempt reach reached
    kindly sunday sundays market nearby near opposite behind beside block sector phase tower flat
    apartment society complex gate main cross stage layout extension nagar vihar colony enclave
    kal parso aaj subah dopahar shaam raat nahin nahi theek thik sahi galat paisa paise rupee rupees
    bhejna bhejo karna karo kardo dedo dena denge lekin kyunki abhi baad jaldi bahut thoda zyada kitna
    customer service support helpline number order orders item items product products return
    started stopped cancel cancels office offices home work place places person people family
    salem's sales panel world altar array baker banker banner banter behalf coarse curse herbal hitch malady malay morbid newton parse parole parley ranch reward santa sauna sitar tricky viral vicar sahara bander banger always""".split()
)

_EXACT = "PLACE-01"
_FUZZY = "PLACE-FUZZY-01"
_HANDOVER = "NAME-HANDOVER-01"


def _edits_within(a: str, b: str, limit: int) -> bool:
    """True if a and b differ by at most `limit` single-letter changes (insert, delete, substitute,
    or swapping two neighbours). Words here are short, so a plain row-by-row distance is plenty."""
    if abs(len(a) - len(b)) > limit:
        return False
    prev = list(range(len(b) + 1))
    prev2: list[int] = []
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cur[j] = min(cur[j], prev2[j - 2] + 1)  # two letters swapped
        prev2, prev = prev, cur
    return prev[len(b)] <= limit


def _limit(word: str) -> int:
    return 1 if len(word) <= 8 else 2


# Fuzzy candidates, grouped by first letter so a word is compared with a few dozen names, not all of them.
_BY_FIRST: dict[str, list[str]] = {}
for _w in sorted(_WORDS):
    if _w.isascii() and len(_w) >= 5:
        _BY_FIRST.setdefault(_w[0], []).append(_w)


def _fuzzy(word: str) -> bool:
    if len(word) < 5 or not word.isascii() or word in _COMMON:
        return False
    lim = _limit(word)
    return any(_edits_within(word, name, lim) for name in _BY_FIRST.get(word[0], ()) if name != word)


def find_place_spans(text: str) -> list[CueSpan]:
    """Cities and localities in the text: exact (PLACE-01) and fuzzy for words of 5+ letters (PLACE-FUZZY-01)."""
    toks = _tokens(text)
    low = [t.text.lower() for t in toks]
    out: list[CueSpan] = []
    skip = -1
    for i, (tok, w) in enumerate(zip(toks, low, strict=True)):
        if i <= skip:
            continue
        if i + 1 < len(toks) and (w, low[i + 1]) in _PAIRS and not toks[i].brk:
            out.append(CueSpan(tok.start, toks[i + 1].end, _EXACT))
            skip = i + 1
        elif w in _WORDS:
            out.append(CueSpan(tok.start, tok.end, _EXACT))
        elif _fuzzy(w):
            out.append(CueSpan(tok.start, tok.end, _FUZZY))
    return out


# ---------------------------------------------------------------- names given as a hand-over

# Words that follow "give it to" / "ko de dena" but are not a person's name.
_NOT_NAME = frozenset(
    """me him her them us you it this that the a an my our your his their someone anyone anybody
    somebody security guard watchman gatekeeper neighbour neighbor neighbours reception receptionist
    office person people family home house door gate courier boss wife husband brother sister father
    mother son daughter friend uncle aunt cousin relative colleague maid driver
    mujhe muje mujko mujhko hume humein hamein usse use usko isko inko unko unhe unhein tumko aapko apko
    kisi koi security guard watchman padosi padosan bhai bhaiya didi beta beti papa mummy maa ghar
    mere meri mera apne
    मुझे हमें उसे उसको इसको उनको तुमको आपको किसी कोई सिक्योरिटी गार्ड पड़ोसी भाई बेटा बेटी पापा मम्मी माँ घर""".split()
)

_GIVE_EN = regex.compile(
    r"(?<![\w])(?:give|hand|leave|deliver|handover|send|pass|drop)\s+"
    r"(?:(?:it|this|that|these|the|my|our|parcel|package|order|\w+)\s+){0,3}?(?:over\s+)?"
    r"(?:to|with)\s+(?:mr\.?|mrs\.?|ms\.?|shri|smt\.?|sri)?\s*(?P<n>[^\s,.;!?]+(?:\s+[A-Z][^\s,.;!?]*)?)",
    regex.I,
)
_WILL_EN = regex.compile(
    r"(?<![\w])(?P<n>[A-Z][^\s,.;!?]+)\s+(?:will|can|would)\s+(?:receive|take|collect|accept|be\s+there)",
)
_KO_HG = regex.compile(
    r"(?<![\w])(?P<n>[^\s,.;!?]+)\s+(?:ko|को)\s+(?:de\s+do|dedo|de\s+dena|de\s+dijiye|dena|de|dijiye|"
    r"दे\s+दो|दे\s+देना|देना|दे|दीजिए|दीजिये)(?![\w])",
    regex.I,
)
_TA = regex.compile(r"(?<![\w])(?P<n>[஀-௿]+?)(?:ிடம்|ிடமும்|இடம்)\s+(?:கொடு|கொடுங்கள்|கொடுத்து)")


def find_handover_names(text: str) -> list[CueSpan]:
    """A person named as the one to receive the parcel: "give it to Rahul", "Rahul ko de dena"."""
    out: list[CueSpan] = []
    for rx in (_GIVE_EN, _WILL_EN, _KO_HG, _TA):
        for m in rx.finditer(text):
            name = m.group("n")
            first = regex.split(r"\s+", name.strip())[0].lower().strip(".,;:!?")
            if first in _NOT_NAME or not first or first.isdigit() or first in _WORDS or _fuzzy(first):
                continue
            out.append(CueSpan(m.start("n"), m.end("n"), _HANDOVER))
    return out


# ---------------------------------------------------------------- a possible name we cannot place

_KNOWN_CAPS = frozenset(
    """i ok okay ji hindi tamil english telugu kannada hinglish stop yes no cod upi otp ndr rto
    monday tuesday wednesday thursday friday saturday sunday january february march april may june july
    august september october november december am pm id sir madam mam thanks thank hi hello dear
    amazon flipkart myntra meesho""".split()
)


def has_possible_name(masked: str) -> bool:
    """True if the cleared text still holds a capitalised Latin word that is not at the start of a
    sentence, not an acronym and not a known word: it could be a name or a place we do not know. The
    model is then not called at all. A name typed in lower case or in another script is not caught here."""
    toks = _tokens(masked)
    for i, t in enumerate(toks):
        w = t.text
        if not (w.isascii() and w[:1].isupper()) or w.startswith("{"):
            continue
        if len(w) <= 4 and w.isupper() or w.lower() in _KNOWN_CAPS:
            continue  # STOP, COD, UPI, OTP: acronyms and known words
        if i == 0 or toks[i - 1].brk:
            continue  # the first word of a sentence is capitalised anyway
        if w.lower() in _COMMON or w.lower() in _WORDS:
            continue
        return True
    return False
