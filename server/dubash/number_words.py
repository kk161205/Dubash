"""Reads amounts said in Tamil, Telugu and Bengali words, such as "எழுநூற்றைம்பது" (750).

The text is cut into known pieces: "ఏడు వందల యాభై" is 7, hundred, 50. Pieces may be written
together or apart. Only a run of pieces that makes one clear amount is changed.
"""

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass

# What a piece does: a number under 100, tens that a unit may follow, tens or hundreds that must
# go on, "one" as in "for one kilo", a part such as "and a half", and the scales.
NUMBER, TENS, OPEN_TENS, ARTICLE, PART, WHOLE = "number", "tens", "open", "article", "part", "whole"
HUNDRED, OPEN_HUNDRED, THOUSAND, OPEN_THOUSAND = "100", "100-", "1000", "1000-"
OPEN = {OPEN_TENS, OPEN_HUNDRED, OPEN_THOUSAND}
Piece = tuple[str, float]

GAP = re.compile(r"[ \t-]*")
DIGITS_BEFORE = re.compile(r"(?<![\d.,])(\d{1,3}) ?$")
MOST_PIECES = 9


@dataclass(frozen=True)
class Speech:
    letters: str
    pieces: dict[str, tuple[Piece, ...]]
    # Short sounds that Tamil puts between two pieces.
    joints: tuple[str, ...]
    # "For", "within" and "only" are written onto the number.
    endings: str
    rupees: str
    lakhs: str


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _known(text: str, kind: str = NUMBER) -> dict[str, tuple[Piece, ...]]:
    """Each spelling in "5:five,fife 6:six" with its value."""
    found: dict[str, tuple[Piece, ...]] = {}
    for one in _nfc(text).split():
        value, words = one.split(":")
        found |= {word: ((kind, float(value)),) for word in words.split(",")}
    return found


# Tamil changes the letters where two words meet: "நூற்று" and "ஐம்பது" become "நூற்றைம்பது".
# With a vowel written after every consonant they join plainly: "nUrru" and "Ympatu".
_SIGNS = dict(zip("ாிீுூெேைொோௌ", "AiIuUeEYoOW", strict=True))
_VOWELS = dict(zip("அஆஇஈஉஊஎஏஐஒஓஔ", "aAiIuUeEYoOW", strict=True))


def _sounds(text: str) -> tuple[str, list[int]]:
    """Tamil as consonants and vowels, with the place of each sound in the text."""
    out, places = "", []
    for at, letter in enumerate(text):
        if letter == "்":
            continue
        sound = _SIGNS.get(letter) or _VOWELS.get(letter)
        # A Latin letter must not look like a vowel.
        out += sound or ("~" if letter.isascii() and letter.isalpha() else letter)
        places.append(at)
        if "க" <= letter <= "ஹ" and text[at + 1 : at + 2] not in {"்", *_SIGNS}:
            out += "a"
            places.append(at)
    return out, [*places, len(text)]


def _tamil() -> dict[str, tuple[Piece, ...]]:
    under_100 = _known(
        "1:ஒன்று,ஒண்ணு,ஒன்னு,ஓன்று 2:இரண்டு,ரெண்டு,இரெண்டு 3:மூன்று,மூணு 4:நான்கு,நாலு"
        " 5:ஐந்து,அஞ்சு,ஐஞ்சு 6:ஆறு 7:ஏழு 8:எட்டு 9:ஒன்பது,ஒம்பது 10:பத்து 11:பதினொன்று,பதினொண்ணு,பதினோரு"
        " 12:பன்னிரண்டு,பன்னிரெண்டு,பன்னெண்டு 13:பதிமூன்று,பதின்மூன்று,பதிமூணு 14:பதினான்கு,பதினாலு"
        " 15:பதினைந்து,பதினஞ்சு,பதினைஞ்சு 16:பதினாறு 17:பதினேழு 18:பதினெட்டு 19:பத்தொன்பது,பத்தொம்பது"
    )
    tens = "20:இருப,இருவ 30:முப்ப 40:நாற்ப,நாப்ப 50:ஐம்ப,அம்ப 60:அறுப,அறுவ 70:எழுப,எழுவ 80:எண்ப,எம்ப"
    before_hundred = (
        "2:இரு,இரண்டு,ரெண்டு 3:முந்,முன்,மு,மூன்று,மூணு 4:நா,நான்கு,நாலு 5:ஐ,ஐந்,அஞ்,அஞ்சு,ஐந்து 6:அறு,ஆறு"
        " 7:எழு,ஏழு 8:எண்,எ,எட்டு 9:ஒன்பது"
    )
    words = dict(under_100)
    for stem, piece in _known(tens).items():
        words |= {f"{stem}து": piece, f"{stem}த்த": ((OPEN_TENS, piece[0][1]),)}
    for ninety in ("தொண்ணூ", "தொன்னூ", "தொண்ணு"):
        words[f"{ninety}று"] = ((NUMBER, 90.0),)
        words |= {f"{ninety}{end}": ((OPEN_TENS, 90.0),) for end in ("ற்ற", "த்த")}
    hundreds = {"": (), **_known(before_hundred)}
    for before, piece in hundreds.items():
        for letter in "நனண" if before else "ந":
            words[f"{before}{letter}ூறு"] = (*piece, (HUNDRED, 100.0))
            for end in ("ற்ற", "த்த"):
                words[f"{before}{letter}ூ{end}"] = (*piece, (OPEN_HUNDRED, 100.0))
    words["தொள்ளாயிரம்"] = ((NUMBER, 9.0), (HUNDRED, 100.0))
    words["தொள்ளாயிரத்த"] = ((NUMBER, 9.0), (OPEN_HUNDRED, 100.0))
    words |= {"ஆயிரம்": ((THOUSAND, 1000.0),), "ஆயிரத்த": ((OPEN_THOUSAND, 1000.0),)}
    words["ஒரு"] = ((ARTICLE, 1.0),)
    sounds: dict[str, tuple[Piece, ...]] = {}
    for word, piece in words.items():
        sound = _sounds(word)[0]
        # An open piece stops before the vowel that joins it to the next one.
        sounds[sound[:-1] if piece[-1][0] in OPEN else sound] = piece
        if piece[0][0] == NUMBER and len(piece) == 1 and sound.endswith("u"):
            # "பத்து" and "ஆயிரம்" become "பத்தாயிரம்".
            sounds[sound[:-1] + _sounds("ஆயிரம்")[0]] = (*piece, (THOUSAND, 1000.0))
            sounds[sound[:-1] + _sounds("ஆயிரத்த்")[0]] = (*piece, (OPEN_THOUSAND, 1000.0))
    return sounds


_TELUGU = _known(
    "1:ఒకటి,ఒక్కటి 2:రెండు 3:మూడు 4:నాలుగు 5:ఐదు,అయిదు 6:ఆరు 7:ఏడు 8:ఎనిమిది,ఎనమిది 9:తొమ్మిది 10:పది 11:పదకొండు"
    " 12:పన్నెండు 13:పదమూడు,పదముడు 14:పద్నాలుగు,పధ్నాలుగు,పదునాలుగు,పదనాలుగు 15:పదిహేను,పదహైదు,పదునైదు"
    " 16:పదహారు,పదిహారు 17:పదిహేడు 18:పద్దెనిమిది,పధ్దెనిమిది,పద్ధెనిమిది,పదునెనిమిది"
    " 19:పందొమ్మిది,పంతొమ్మిది,పంధొమ్మిది 25:పాతిక"
) | _known(
    "20:ఇరవై,ఇరవయ్ 30:ముప్పై,ముప్ఫై,ముఫ్ఫై,ముప్పయ్ 40:నలభై,నలబై,నలభయ్ 50:యాభై,యాబై,యాభయ్ 60:అరవై,అరవయ్"
    " 70:డెబ్బై,డెబ్భై,డెబ్బయ్ 80:ఎనభై,ఎనబై,ఎనభయ్ 90:తొంభై,తొంబై,తొంభయ్",
    TENS,
)
_TELUGU |= {
    word: (((HUNDRED, 100.0),))
    for word in ("వంద", "వందలు", "వందల", "వందలే", "వందే", "నూరు", "నూట", "నూటా")
}
_TELUGU |= {word: ((THOUSAND, 1000.0),) for word in ("వెయ్యి", "వేయి", "వేలు", "వేల", "వేలే")}
_TELUGU |= {
    # "ఏడొందలు", as people say it.
    f"{start}ొంద{end}": ((NUMBER, float(value)), (HUNDRED, 100.0))
    for value, start in enumerate(("రెండ", "మూడ", "నాలుగ", "ఐద", "ఆర", "ఏడ", "ఎనిమిద", "తొమ్మిద"), 2)
    for end in ("లు", "ల", "లే")
}
_TELUGU |= {word: ((ARTICLE, 1.0),) for word in ("ఒక", "ఒక్క")}

_BENGALI = _known(
    "1:এক 2:দুই 3:তিন 4:চার 5:পাঁচ,পাচ 6:ছয় 7:সাত 8:আট 9:নয় 10:দশ 11:এগারো,এগার 12:বারো,বার 13:তেরো,তের"
    " 14:চৌদ্দ,চোদ্দ,চোদ্দো 15:পনেরো,পনের 16:ষোলো,ষোল 17:সতেরো,সতের 18:আঠারো,আঠার 19:উনিশ,ঊনিশ 20:বিশ"
    " 20:কুড়ি 21:একুশ 22:বাইশ 23:তেইশ 24:চব্বিশ 25:পঁচিশ,পচিশ 26:ছাব্বিশ 27:সাতাশ 28:আটাশ,আঠাশ 29:উনত্রিশ"
    " 29:ঊনত্রিশ 30:ত্রিশ,তিরিশ 31:একত্রিশ 32:বত্রিশ 33:তেত্রিশ 34:চৌত্রিশ 35:পঁয়ত্রিশ,পয়ত্রিশ 36:ছত্রিশ"
    " 37:সাঁইত্রিশ 37:সাইত্রিশ 38:আটত্রিশ 39:উনচল্লিশ,ঊনচল্লিশ 40:চল্লিশ 41:একচল্লিশ 42:বিয়াল্লিশ 43:তেতাল্লিশ"
    " 44:চুয়াল্লিশ"
    " 45:পঁয়তাল্লিশ,পয়তাল্লিশ 46:ছেচল্লিশ 47:সাতচল্লিশ 48:আটচল্লিশ 49:উনপঞ্চাশ,ঊনপঞ্চাশ 50:পঞ্চাশ 51:একান্ন"
    " 52:বাহান্ন,বায়ান্ন 53:তিপ্পান্ন 54:চুয়ান্ন 55:পঞ্চান্ন 56:ছাপ্পান্ন 57:সাতান্ন 58:আটান্ন 59:উনষাট,ঊনষাট"
    " 60:ষাট 61:একষট্টি 62:বাষট্টি 63:তেষট্টি 64:চৌষট্টি 65:পঁয়ষট্টি,পয়ষট্টি 66:ছেষট্টি 67:সাতষট্টি 68:আটষট্টি"
    " 69:উনসত্তর,ঊনসত্তর 70:সত্তর 71:একাত্তর 72:বাহাত্তর 73:তিয়াত্তর 74:চুয়াত্তর 75:পঁচাত্তর,পচাত্তর"
    " 76:ছিয়াত্তর 77:সাতাত্তর 78:আটাত্তর 79:উনআশি,ঊনআশি,উনাশি,ঊনাশি 80:আশি 81:একাশি 82:বিরাশি 83:তিরাশি"
    " 84:চুরাশি 85:পঁচাশি,পচাশি 86:ছিয়াশি 87:সাতাশি 88:অষ্টাশি,আটাশি 89:উননব্বই,ঊননব্বই 90:নব্বই 91:একানব্বই"
    " 92:বিরানব্বই 93:তিরানব্বই 94:চুরানব্বই 95:পঁচানব্বই,পচানব্বই 96:ছিয়ানব্বই 97:সাতানব্বই 98:আটানব্বই"
    " 99:নিরানব্বই"
)
_BENGALI |= {word: ((HUNDRED, 100.0),) for word in ("শো", "শ", "শত")}
_BENGALI |= {"হাজার": ((THOUSAND, 1000.0),)}
_BENGALI |= {
    # The short forms stand only before "শো": "দুশো" and "ন'শো".
    f"{short}{mark}{end}": ((NUMBER, value), (HUNDRED, 100.0))
    for short, value in (("দু", 2.0), ("ছ", 6.0), ("ন", 9.0))
    for mark in ("", "'")
    for end in ("শো", "শ")
}
_BENGALI |= {
    _nfc(word): ((kind, value),)
    for word, kind, value in (
        ("সাড়ে", PART, 0.5),
        ("সোয়া", PART, 0.25),
        ("পৌনে", PART, -0.25),
        ("দেড়", WHOLE, 1.5),
        ("আড়াই", WHOLE, 2.5),
    )
}

SPEECH = (
    Speech(
        "\u0b80-\u0bff",
        _tamil(),
        ("", "u", "i", "uப", "uத", "uக", "uச", "iப", "iத", "iக", "iச"),
        r"(?:ககu(?:ள(?:ளa|ளE|E)?|மEல)?|தAன|E)",
        r"ரூபாய்|ரூபா|ரூ(?![\u0b80-\u0bff])",
        r"(?:இ?லட்ச|கோடி)\S*",
    ),
    Speech(
        "\u0c00-\u0c7f",
        _TELUGU,
        ("",),
        r"కి|కు|కే|లోపు|లోపల|లో|లోనే|వరకు|దాకా|కన్నా|నుంచి|నుండి",
        r"రూపాయ(?:లు|ల|ి)?|రూ(?![\u0c00-\u0c7f])",
        r"(?:లక్ష|కోటి|కోట్ల)\S*",
    ),
    Speech(
        "\u0980-\u09ff",
        _BENGALI,
        ("",),
        _nfc(r"র|য়|তে|ই|ও|টা|টি|খানা"),
        r"টাকা",
        r"(?:লাখ|লক্ষ|কোটি)\S*",
    ),
)


def _hundreds(count: float | None, before: float) -> bool:
    """Seven hundred, or "twelve hundred" for 1200, but not "ten hundred"."""
    return count is None or count <= 9 or (count % 10 != 0 and not before)


def _value(pieces: list[Piece]) -> float | None:
    """One clear amount, or None. "Six seven hundred" is two amounts, so it is none."""
    total, now, part, scale = 0.0, None, 0.0, 10_000.0
    tens = article = False
    for kind, value in pieces:
        if kind in (HUNDRED, OPEN_HUNDRED, THOUSAND, OPEN_THOUSAND):
            if value >= scale or (value == 100 and not _hundreds(now, total)):
                return None
            total += ((1 if now is None else now) + part) * value
            now, part, scale, tens, article = None, 0.0, value, False, False
        elif article or (part and kind != NUMBER):
            return None
        elif kind == PART:
            if now is not None:
                return None
            part = value
        elif now is not None:
            if not tens or kind != NUMBER or value > 9:
                return None
            now, tens = now + value, False
        else:
            now, tens, article = value, kind in (TENS, OPEN_TENS), kind == ARTICLE
    if part or article or (now is not None and now != int(now)):
        return None
    total += now or 0
    return total if total and total == int(total) else None


def _runs(speech: Speech, text: str, at: int, pieces: list[Piece]) -> Iterator[tuple[int, list]]:
    """Every way to read pieces from this place on, with the place where each one ends."""
    if len(pieces) >= MOST_PIECES:
        return
    for length in range(min(MOST_LETTERS, len(text) - at), 0, -1):
        piece = speech.pieces.get(text[at : at + length])
        if piece is None:
            continue
        end, read = at + length, [*pieces, *piece]
        yield end, read
        starts = set()
        for joint in speech.joints if piece[-1][0] in OPEN else ("",):
            if text.startswith(joint, end):
                starts |= {end + len(joint), GAP.match(text, end + len(joint)).end()}
        for start in sorted(starts):
            yield from _runs(speech, text, start, read)


MOST_LETTERS = max(len(word) for speech in SPEECH for word in speech.pieces)


def _longest(speech: Speech, text: str, at: int, places: list[int], words: str):
    """The longest clear amount that begins here: its end and its value."""
    letter = re.compile(f"[{speech.letters}]")
    best = None
    for end, pieces in _runs(speech, text, at, []):
        if best and end <= best[0] or (value := _value(pieces)) is None:
            continue
        is_open = pieces[-1][0] in OPEN
        whole = places[end - 1] + 1 if end else 0
        rest = words[places[end] :] if end < len(places) else ""
        if is_open and text[end : end + 1] in ("u", "i"):
            end += 1  # "எழுநூற்றுக்கு" is "for 700".
        ending = re.compile(rf"(?:{speech.endings})(?![\w{speech.letters}])").match(text, end)
        # The sign that kills a vowel has no sound of its own.
        free = not letter.match(rest) or (end < len(text) and not letter.match(words[whole:]))
        if ending or (free and not is_open):
            best = end, value
    return best


def amounts_in_digits(words: str) -> str:
    """The words with Tamil, Telugu and Bengali amounts in digits.

    As in Hindi, numbers under 100 are changed only before the word for rupees.
    """
    for speech in SPEECH:
        if re.search(f"[{speech.letters}]", words):
            words = _in_digits(speech, _nfc(words))
    return words


def _in_digits(speech: Speech, words: str) -> str:
    tamil = speech is SPEECH[0]
    text, places = _sounds(words) if tamil else (words, list(range(len(words) + 1)))
    letter = re.compile(f"[{speech.letters}]")
    found: list[tuple[int, int, float]] = []
    at = 0
    while at < len(text):
        place = places[at]
        inside = place and (letter.match(words[place - 1]) or words[place - 1] == "'")
        if letter.match(words[place]) and not inside:
            if best := _longest(speech, text, at, places, words):
                found.append((at, *best))
                at = best[0]
                continue
        at += 1
    lakhs = re.compile(rf"\s*(?:{speech.lakhs})")
    lakhs_before = re.compile(rf"(?<![{speech.letters}])(?:{speech.lakhs})\s*$")
    rupees = re.compile(rf"\s*(?:{speech.rupees})")
    out, done = "", 0
    for index, (start, end, value) in enumerate(found):
        first, last = places[start], places[end]
        beside = [
            other
            for other in found[max(index - 1, 0) : index + 2]
            if other[0] != start
            and not words[min(places[other[1]], last) : max(places[other[0]], first)].strip(" -")
        ]
        before = words[:first]
        if beside or lakhs.match(words, last) or lakhs_before.search(before):
            continue
        if digits := DIGITS_BEFORE.search(before):
            if value not in (100, 1000):
                continue
            value *= int(digits[1])
            first = digits.start()
        if value < 100 and not rupees.match(words, last):
            continue
        out += words[done:first] + f"{value:.0f}"
        done = last
    return out + words[done:]
