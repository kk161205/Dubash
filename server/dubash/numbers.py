"""Reads prices that were said in words, such as "साढ़े छह सौ", "saade chhe sau" or "six fifty"."""

import re

from .number_words import amounts_in_digits

_HINDI = """एक|दो|तीन|चार|पाँच,पांच|छह,छः,छे,छ|सात|आठ|नौ|दस|ग्यारह|बारह|तेरह|चौदह|पंद्रह,पन्द्रह|सोलह
|सत्रह|अठारह,अट्ठारह|उन्नीस|बीस|इक्कीस|बाईस,बाइस|तेईस,तेइस|चौबीस|पच्चीस|छब्बीस|सत्ताईस,सत्ताइस
|अट्ठाईस,अठ्ठाइस|उनतीस,उन्तीस|तीस|इकतीस,इकत्तीस|बत्तीस|तैंतीस,तेंतीस|चौंतीस|पैंतीस|छत्तीस|सैंतीस
|अड़तीस|उनतालीस,उन्तालीस|चालीस|इकतालीस|बयालीस|तैंतालीस,तिरालीस|चौवालीस,चवालीस|पैंतालीस
|छियालीस|सैंतालीस|अड़तालीस|उनचास|पचास|इक्यावन|बावन|तिरपन|चौवन|पचपन|छप्पन|सत्तावन|अट्ठावन,अठावन
|उनसठ|साठ|इकसठ|बासठ|तिरसठ|चौंसठ|पैंसठ|छियासठ|सड़सठ|अड़सठ|उनहत्तर|सत्तर|इकहत्तर|बहत्तर|तिहत्तर
|चौहत्तर|पचहत्तर|छिहत्तर|सतहत्तर|अठहत्तर|उनासी,उन्यासी|अस्सी|इक्यासी|बयासी|तिरासी|चौरासी|पचासी
|छियासी|सत्तासी|अट्ठासी,अठासी|नवासी|नब्बे|इक्यानवे|बानवे|तिरानवे|चौरानवे|पचानवे,पंचानवे|छियानवे
|सत्तानवे|अट्ठानवे,अठानवे|निन्यानवे"""
_ENGLISH = """one two three four five six seven eight nine ten eleven twelve thirteen fourteen
fifteen sixteen seventeen eighteen nineteen"""
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety"


# The same words the way people type them. Those that are also English, such as "do" and "so",
# count only in a run with "sau" or "hazaar".
_TYPED = """ek|do|teen,tin|char,chaar|paanch,panch|chhe,chhah,chheh,che,chah|saat,sat|aath,aat|nau
|das|gyarah,gyara|barah,bara,baarah|terah,tera|chaudah|pandrah,pandra|solah,sola|satrah|atharah,athara
|unnis|bees,bis|ikkis|bais,baais|teis|chaubis|pachis,pachchis|chabbis|sattais|atthais|untis|tees,tis
|ikattis|battis|taintis|chauntis|paintis|chhattis|saintis|adtis|untalis|chalis,chaalis,chalees
|iktalis|bayalis|taintalis|chawalis|paintalis,paintalees|chhiyalis|saintalis|adtalis|unchas
|pachas,pachaas|ikyavan|bavan|tirpan|chauvan|pachpan|chhappan|sattavan|atthavan|unsath|saath,sath
|iksath|basath|tirsath|chausath|painsath|chhiyasath|sadsath|adsath|unhattar|sattar|ikhattar|bahattar
|tihattar|chauhattar|pachhattar,pichhattar|chhihattar|sathattar|athhattar|unasi|assi|ikyasi|bayasi
|tirasi|chaurasi|pachasi|chhiyasi|sattasi|atthasi|navasi|nabbe|ikyanve|banve|tiranve|chauranve
|pachanve|chhiyanve|sattanve|atthanve|ninyanve"""
# Marathi joins the number and the hundred: "sahashe" is 600.
_HUNDREDS = """shambhar,शंभर,एकशे,ekshe|दोनशे,donshe|तीनशे,teenshe,tinshe|चारशे,charshe
|पाचशे,पाचशें,pachshe,paachshe|सहाशे,sahashe,sahshe|सातशे,satshe,saatshe|आठशे,athshe,aathshe
|नऊशे,naushe,nausheh"""
_MARATHI = """एकवीस:21 बावीस:22 तेवीस:23 चोवीस:24 पंचवीस:25 सव्वीस:26 सत्तावीस:27 अठ्ठावीस:28 एकोणतीस:29
एकतीस:31 तेहतीस:33 चौतीस:34 पस्तीस:35 छत्तीस:36 सदतीस:37 अडतीस:38 एकोणचाळीस:39 चाळीस:40 एक्केचाळीस:41
बेचाळीस:42 त्रेचाळीस:43 चव्वेचाळीस:44 पंचेचाळीस:45 सेहेचाळीस:46 सत्तेचाळीस:47 अठ्ठेचाळीस:48 एकोणपन्नास:49
पन्नास:50 एक्कावन्न:51 बावन्न:52 त्रेपन्न:53 चोपन्न:54 पंचावन्न:55 छप्पन्न:56 सत्तावन्न:57 अठ्ठावन्न:58 एकोणसाठ:59
साठ:60 एकसष्ट:61 बासष्ट:62 त्रेसष्ट:63 चौसष्ट:64 पासष्ट:65 सहासष्ट:66 सदुसष्ट:67 अडुसष्ट:68 एकोणसत्तर:69
एकाहत्तर:71 बाहत्तर:72 त्र्याहत्तर:73 चौऱ्याहत्तर:74 पंचाहत्तर:75 शहात्तर:76 सत्याहत्तर:77 अठ्ठ्याहत्तर:78
एकोणऐंशी:79 ऐंशी:80 एक्क्याऐंशी:81 ब्याऐंशी:82 त्र्याऐंशी:83 चौऱ्याऐंशी:84 पंच्याऐंशी:85 शहाऐंशी:86
सत्त्याऐंशी:87 अठ्ठ्याऐंशी:88 एकोणनव्वद:89 नव्वद:90 पंच्याण्णव:95 नव्व्याण्णव:99 दहा:10 वीस:20 पाच:5 सहा:6
pannas:50 annas:50 aishi:80 navvad:90 panchahattar:75 pachhattar:75 panchavis:25 panchvis:25
dahaa:10 panchavanna:55 panchechalis:45 pasashta:65 panchyannav:95"""


def _plain(word: str) -> str:
    """One spelling for letters that can be written in two ways."""
    return word.replace("ढ़", "ढ़").replace("ड़", "ड़").replace("ज़", "ज़").lower()


UNITS = {
    _plain(word.strip()): value
    for value, words in enumerate(_HINDI.split("|"), 1)
    for word in words.split(",")
}
UNITS |= {word: value for value, word in enumerate(_ENGLISH.split(), 1)}
TYPED = {
    word.strip(): value
    for value, words in enumerate(_TYPED.split("|"), 1)
    for word in words.split(",")
}
UNITS = TYPED | UNITS
UNITS |= {_plain(word): int(value) for word, value in (one.split(":") for one in _MARATHI.split())}
HUNDREDS = {
    _plain(word.strip()): value * 100
    for value, words in enumerate(_HUNDREDS.split("|"), 1)
    for word in words.split(",")
}
TENS = {word: value * 10 for value, word in enumerate(_TENS.split(), 2)}
SCALES = {_plain("सौ"): 100, "hundred": 100, "thousand": 1000}
SCALES |= {"sau": 100, "hazaar": 1000, "hazar": 1000, "hajar": 1000, "hajaar": 1000}
SCALES |= {_plain(word): 1000 for word in ("हज़ार", "हजार")}
# These change the scale that follows: साढ़े छह सौ is 650, and डेढ़ सौ is 150.
PARTS = {_plain("साढ़े"): 0.5, _plain("सवा"): 0.25, _plain("पौने"): -0.25}
PARTS |= {"saadhe": 0.5, "sadhe": 0.5, "saade": 0.5, "sade": 0.5, "saarhe": 0.5, "sarhe": 0.5}
PARTS |= {"sava": 0.25, "sawa": 0.25, "paune": -0.25, "pone": -0.25}
PARTS |= {_plain("साडे"): 0.5, "सव्वा": 0.25, "पावणे": -0.25}
WHOLE = {_plain("डेढ़"): 1.5, _plain("ढाई"): 2.5}
WHOLE |= {"dedh": 1.5, "derh": 1.5, "dhai": 2.5, "dhaai": 2.5, "adhai": 2.5}
ENGLISH = {word: value for value, word in enumerate(_ENGLISH.split(), 1)}
KNOWN = UNITS.keys() | TENS.keys() | SCALES.keys() | PARTS.keys() | WHOLE.keys() | HUNDREDS.keys()
# The digits of the nine Indian scripts, from Hindi to Malayalam.
INDIAN_DIGITS = {zero + digit: str(digit) for zero in map(ord, "०০੦૦୦௦౦೦൦") for digit in range(10)}
# "saat sau saath" is 760, but "saat sau saath mein GST" is 700 together with the tax.
WITH = re.compile(r"\s*(?:mein|me|gst|bill|delivery)\b", re.IGNORECASE)
# "36 हज़ार" mixes digits and words.
SHORT_FORM = re.compile(
    r"(?<![\d,.])(\d{1,3}(?:\.\d{1,2})?)\s*"
    r"(सौ|हज़ार|हज़ार|हजार|hundred|thousand|sau|hazaa?r|hajaa?r|k)(?![\u0900-\u0963A-Za-z])",
    re.IGNORECASE,
)
JOINED = re.compile(r"(साडे|साढ़े|सव्वा|पावणे)(?=[\u0900-\u0963])")
# "7 so de do", where "so" is the Hindi hundred.
TYPED_HUNDRED = re.compile(
    r"(?<![\d.,])(\d{1,2}) so(?=\s+(?:de|do|le|lo|lag\w*|ka|mein|rup\w*|final|last)\b|\W*$)",
    re.IGNORECASE,
)
# The end of a number that is not in the lists. The amount before it is then not the whole price.
UNREAD = re.compile(
    r"(?:हत्तर|सष्ट|वन्न|पन्न|ऐंशी|ण्णव|व्वद|चाळीस|तीस|वीस)$|(?:hattar|ashta|vanna|annav|chalis)$"
)
WORD = re.compile(r"[\u0900-\u0963]+|[A-Za-z]+")


def _pair(words: list[str]) -> int | None:
    """ "Seven sixty" and "twelve fifty-five", as people say prices in English."""
    if not 2 <= len(words) <= 4 or any(w not in ENGLISH and w not in TENS for w in words):
        return None
    for cut in range(1, len(words)):
        first, last = words[:cut], words[cut:]
        if last[0] in TENS and all(
            len(part) == 1 or (len(part) == 2 and part[0] in TENS and ENGLISH.get(part[1], 10) < 10)
            for part in (first, last)
        ):
            hundreds = sum(TENS.get(w) or ENGLISH[w] for w in first)
            return hundreds * 100 + sum(TENS.get(w) or ENGLISH[w] for w in last)
    return None


def _amount(words: list[str]) -> int | None:
    """The value of a run of number words, or None if it is not one clear amount."""
    if (pair := _pair(words)) is not None:
        return pair
    total, current, part = 0.0, None, 0.0
    last_scale = None
    for word in words:
        if word == "and":
            continue
        if word in PARTS:
            if current is not None:
                return None
            part = PARTS[word]
        elif word in HUNDREDS:
            if current is not None or last_scale == 100:
                return None
            total += HUNDREDS[word] + part * 100
            part, last_scale = 0.0, 100
        elif word in WHOLE:
            if current is not None:
                return None
            current = WHOLE[word]
        elif word in TENS:
            if current is not None:
                return None
            current = TENS[word]
        elif word in UNITS:
            if current is not None and not (current in TENS.values() and UNITS[word] < 10):
                return None
            current = (current or 0) + UNITS[word]
        else:
            scale = SCALES[word]
            if last_scale is not None and scale >= last_scale:
                return None
            total += ((1 if current is None else current) + part) * scale
            current, part, last_scale = None, 0.0, scale
    if last_scale is None or part:
        return None
    total += current or 0
    return int(total) if total == int(total) else None


def _known(word: str) -> str:
    """Marathi adds a "च" for "only": "साठच" is a firm 60. "साडेसातशे" is written as one word."""
    if word not in KNOWN and word.endswith("च") and word[:-1] in KNOWN:
        return word[:-1]
    return word


def _short(found: re.Match[str]) -> str:
    value = float(found[1]) * SCALES.get(_plain(found[2]), 1000)
    return f"{value:.0f}"


# "2 हज़ार 50" is one amount.
AND_SOME = re.compile(
    r"(?<![\d,.])(\d{1,3})\s*(?:हज़ार|हज़ार|हजार|thousand|hazaa?r|hajaa?r)\s+(?:and\s+)?(\d{1,3})(?!\d)"
    r"(?=\s*(?:$|[.,।?!]|rup|rs\b|रुप|₹|mein\b|me\b|lag|ka\b|each|per|में|लग|का(?![\u0900-\u0963])))",
    re.IGNORECASE,
)
FEW_RUPEES = re.compile(
    r"([^\W\d_](?:[^\W\d_]|[\u0900-\u0963])*)\s+(?=(?:rupees?|rupaye|rupay|rs|percent)\b|रुपये|रुपए|रुपया"
    r"|प्रतिशत|परसेंट)",
    re.IGNORECASE,
)


def _few(found: re.Match[str]) -> str:
    """ "Ten rupees" and "eight percent" are amounts, although they are small.

    The end of a longer number is not."""
    before = found.string[: found.start()].split()
    value = {**ENGLISH, **UNITS, **TENS}.get(_plain(found[1]))
    if value is None or value >= 100 or (before and _plain(before[-1]) in {*KNOWN, "and"}):
        return found[0]
    return f"{value} "


def small_number(*words: str) -> float | None:
    """The value of "ढाई", "twenty four" or "साढ़े तीन", or None if it is no number under 100."""
    first, *rest = (_plain(word) for word in words)
    units = {**ENGLISH, **UNITS, **TENS}
    if not rest:
        return WHOLE.get(first, units.get(first))
    last = units.get(rest[0])
    if last is None:
        return None
    if first in PARTS:
        return last + PARTS[first]
    return TENS[first] + last if first in TENS and last < 10 else None


def with_digits(text: str) -> str:
    """Write amounts of 100 or more in digits. Anything unclear stays as it was."""
    text = re.sub(r"(?<![\d-])(\d)-(\d)-(\d)(?![\d-])", r"\1\2\3", text.translate(INDIAN_DIGITS))
    text = amounts_in_digits(text)
    text = AND_SOME.sub(lambda found: str(int(found[1]) * 1000 + int(found[2])), text)
    text = FEW_RUPEES.sub(_few, JOINED.sub(r"\1 ", text))
    text = SHORT_FORM.sub(_short, TYPED_HUNDRED.sub(r"\1 sau", text))
    out: list[str] = []
    run: list[str] = []
    start = end = last = 0
    done = 0

    def close() -> None:
        nonlocal done
        while run and run[-1] == "and":
            run.pop()
        value = _amount(run) if run else None
        if value is not None:
            out.append(text[done:start] + str(value))
            done = end
        run.clear()

    for found in WORD.finditer(text):
        word = _known(_plain(found[0]))
        joined = not run or not text[last : found.start()].strip(" -")
        if not joined:
            close()
        if word in ("saath", "sath") and WITH.match(text, found.end()):
            close()
        elif word in KNOWN or (word == "and" and run):
            if not run:
                start = found.start()
            run.append(word)
            last = found.end()
            if word != "and":
                end = found.end()
        elif run and UNREAD.search(word):
            run.clear()
        else:
            close()
    close()
    return "".join(out) + text[done:]
