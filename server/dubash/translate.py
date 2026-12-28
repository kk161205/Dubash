"""The only place that calls Sarvam Translate. It puts the report into the user's language."""

import re
import unicodedata
from collections.abc import Iterable

from sarvamai import SarvamAI

from .credits import CreditGuard, translate_paise
from .languages import LANGUAGES

TRANSLATE_MODEL = "sarvam-translate:v1"
MAX_CHARACTERS = 2000


# Stands for a supplier's name, which Sarvam Translate once turned into another name.
MARK = re.compile(r"@(\d+)")


# Sarvam Translate lets the speaker be a man, but these two languages have a woman's voice here.
# The Punjabi voice is a man's, and in the other languages "I do" is the same for everyone.
AS_A_WOMAN = {
    "Marathi": (re.compile(r"(?<!\S)मी(?!\S)"), {"तो": "ते", "लो": "ले"}),
    "Gujarati": (re.compile(r"(?<!\S)હું(?!\S)"), {"ગયો": "ગઈ", "્યો": "ી", "તો": "તી"}),
}
# Vowel signs are not in \w, so the end of a word is found with the letters of both scripts.
# "किलो" is a kilo, not something that Dubash did.
LETTER = r"[\u0900-\u0963\u0a80-\u0aff]"


# In Hindi these endings can only mean "I", with or without the word for it.
HINDI_I = re.compile(r"([ऊू][ँं]?ग)ा(?![\u0900-\u0963])|(?<=[तह])ा( हू[ँं])")
HINDI_DID = re.compile(r"(मैं [^।?!]*?)(?:(सकत)ा(?! है)|नहीं (पा)या)")


def as_a_woman(text: str, language: str) -> str:
    """Changes "I do" and "I did" in the sentences where Dubash speaks of herself."""
    if language == "Hindi":
        text = HINDI_I.sub(lambda found: f"{found[1] or ''}ी{found[2] or ''}", text)
        return HINDI_DID.sub(
            lambda found: found[1] + (f"{found[2]}ी" if found[2] else f"नहीं {found[3]}ई"), text
        )
    if language not in AS_A_WOMAN:
        return text
    speaks, endings = AS_A_WOMAN[language]
    ending = re.compile(rf"(?<={LETTER})(?<!कि)({'|'.join(endings)})(?!{LETTER})")
    return "".join(
        ending.sub(lambda found: endings[found[1]], part) if speaks.search(part) else part
        for part in re.split(r"(?<=[.?!।])", text)
    )


class NumbersChanged(Exception):
    """A price, a day or a name was lost or changed, so the translation must not be shown."""


def numbers_in(text: str) -> list[str]:
    """Every number, in ordinary digits and without commas, whatever the order."""
    plain = "".join(
        str(unicodedata.digit(letter)) if letter.isdecimal() else letter for letter in text
    )
    return sorted(re.findall(r"\d+(?:\.\d+)?", re.sub(r"(?<=\d),(?=\d)", "", plain)))


class SarvamTranslate:
    def __init__(self, client: SarvamAI, guard: CreditGuard) -> None:
        self._client = client
        self._guard = guard

    def from_english(self, text: str, language: str, names: Iterable[str] = ()) -> str:
        """The same text in another language. Refused if any number is not the same.

        `names` are left exactly as they are.
        """
        names = list(names)
        return self._in_parts(text.strip(), language, names, [r"(?<=[.!?])\s+", r"(?<=,)\s+"])

    def _in_parts(self, text: str, language: str, names: list[str], cuts: list[str]) -> str:
        """If a number gets lost, each sentence is translated alone, and then each clause.

        "40 plastic chairs, by 2 January, at most ₹650 each" lost one every time in Bengali, so
        that the user got English.
        """
        try:
            return self._translated(text, language, names)
        except NumbersChanged:
            for at, cut in enumerate(cuts, 1):
                if len(parts := re.split(cut, text)) > 1:
                    return " ".join(
                        self._in_parts(one, language, names, cuts[at:]) for one in parts
                    )
            raise

    def _translated(self, text: str, language: str, names: list[str]) -> str:
        kept = sorted(set(names), key=len, reverse=True)
        if kept:
            whole = "|".join(rf"(?<!\w){re.escape(name)}(?!\w)" for name in kept)
            text = re.sub(whole, lambda found: f"@{kept.index(found[0]) + 1}", text)
        if not text.strip() or len(text) > MAX_CHARACTERS:
            raise ValueError(f"Text must have 1 to {MAX_CHARACTERS} characters.")
        with self._guard.paid_request(
            "sarvam-translate", translate_paise(len(text)), f"{len(text)} characters"
        ):
            reply = self._client.text.translate(
                input=text,
                source_language_code="en-IN",
                target_language_code=LANGUAGES[language].code,
                model=TRANSLATE_MODEL,
                numerals_format="international",
            )
        translated = as_a_woman(reply.translated_text, language)
        if numbers_in(translated) != numbers_in(text) or (
            sorted(MARK.findall(translated)) != sorted(MARK.findall(text))
        ):
            raise NumbersChanged("The translation changed a number or a name.")
        return MARK.sub(lambda found: kept[int(found[1]) - 1], translated) if kept else translated
