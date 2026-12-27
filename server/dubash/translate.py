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
                # Dubash speaks with a woman's voice.
                speaker_gender="Female",
                numerals_format="international",
            )
        translated = reply.translated_text
        if numbers_in(translated) != numbers_in(text) or (
            sorted(MARK.findall(translated)) != sorted(MARK.findall(text))
        ):
            raise NumbersChanged("The translation changed a number or a name.")
        return MARK.sub(lambda found: kept[int(found[1]) - 1], translated) if kept else translated
