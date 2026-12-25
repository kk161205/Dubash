"""Reads prices that were said in words, such as "साढ़े छह सौ" or "six hundred and fifty"."""

import re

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


def _plain(word: str) -> str:
    """One spelling for letters that can be written in two ways."""
    return word.replace("ढ़", "ढ़").replace("ड़", "ड़").replace("ज़", "ज़").lower()


UNITS = {
    _plain(word.strip()): value
    for value, words in enumerate(_HINDI.split("|"), 1)
    for word in words.split(",")
}
UNITS |= {word: value for value, word in enumerate(_ENGLISH.split(), 1)}
TENS = {word: value * 10 for value, word in enumerate(_TENS.split(), 2)}
SCALES = {_plain("सौ"): 100, "hundred": 100, "thousand": 1000}
SCALES |= {_plain(word): 1000 for word in ("हज़ार", "हजार")}
# These change the scale that follows: साढ़े छह सौ is 650, and डेढ़ सौ is 150.
PARTS = {_plain("साढ़े"): 0.5, _plain("सवा"): 0.25, _plain("पौने"): -0.25}
WHOLE = {_plain("डेढ़"): 1.5, _plain("ढाई"): 2.5}
# "36 हज़ार" mixes digits and words.
SHORT_FORM = re.compile(
    r"(?<![\d,.])(\d{1,3})\s*(सौ|हज़ार|हज़ार|हजार|hundred|thousand)(?![\u0900-\u0963A-Za-z])",
    re.IGNORECASE,
)
WORD = re.compile(r"[\u0900-\u0963]+|[A-Za-z]+")


def _amount(words: list[str]) -> int | None:
    """The value of a run of number words, or None if it is not one clear amount."""
    total, current, part = 0.0, None, 0.0
    last_scale = None
    for word in words:
        if word == "and":
            continue
        if word in PARTS:
            if current is not None:
                return None
            part = PARTS[word]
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


def with_digits(text: str) -> str:
    """Write amounts of 100 or more in digits. Anything unclear stays as it was."""
    text = SHORT_FORM.sub(lambda m: str(int(m[1]) * SCALES[_plain(m[2])]), text)
    known = UNITS.keys() | TENS.keys() | SCALES.keys() | PARTS.keys() | WHOLE.keys()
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
        word = _plain(found[0])
        joined = not run or not text[last : found.start()].strip(" -")
        if not joined:
            close()
        if word in known or (word == "and" and run):
            if not run:
                start = found.start()
            run.append(word)
            last = found.end()
            if word != "and":
                end = found.end()
        else:
            close()
    close()
    return "".join(out) + text[done:]
