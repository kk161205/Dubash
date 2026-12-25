"""The only place that calls Sarvam Translate. It puts the report into the user's language."""

import re
import unicodedata

from sarvamai import SarvamAI

from .credits import CreditGuard, translate_paise
from .languages import LANGUAGES

TRANSLATE_MODEL = "sarvam-translate:v1"
MAX_CHARACTERS = 2000


class NumbersChanged(Exception):
    """A price or a day was lost or changed, so the translation must not be shown."""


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

    def from_english(self, text: str, language: str) -> str:
        """The same text in another language. Refused if any number is not the same."""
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
        if numbers_in(reply.translated_text) != numbers_in(text):
            raise NumbersChanged("The translation changed a number.")
        return reply.translated_text
