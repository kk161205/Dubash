"""The languages that the user may write, speak and read. Suppliers hear Hindi and English."""

import re
from dataclasses import dataclass
from typing import Literal

from .conversations.store import language_of

UserLanguage = Literal[
    "Hindi",
    "English",
    "Bengali",
    "Gujarati",
    "Kannada",
    "Malayalam",
    "Marathi",
    "Odia",
    "Punjabi",
    "Tamil",
    "Telugu",
]


@dataclass(frozen=True)
class Language:
    code: str
    # Bulbul reads the report with this voice.
    voice: str
    # Letters that only this language uses, among the languages here.
    letters: str | None = None


LANGUAGES: dict[str, Language] = {
    "Hindi": Language("hi-IN", "ishita_hi_banking"),
    "English": Language("en-IN", "ishita_en_customer"),
    "Bengali": Language("bn-IN", "roopa_bn_conversational", "\u0980-\u09ff"),
    "Gujarati": Language("gu-IN", "pooja_gu_customer", "\u0a80-\u0aff"),
    "Kannada": Language("kn-IN", "chaitra_kn_conversation", "\u0c80-\u0cff"),
    "Malayalam": Language("ml-IN", "sreejith_ml_customer", "\u0d00-\u0d7f"),
    "Marathi": Language("mr-IN", "ishita_mr_conversational"),
    "Odia": Language("od-IN", "ipsita_or_customer", "\u0b00-\u0b7f"),
    "Punjabi": Language("pa-IN", "anand_pa_customer", "\u0a00-\u0a7f"),
    "Tamil": Language("ta-IN", "nila_ta_customer", "\u0b80-\u0bff"),
    "Telugu": Language("te-IN", "kavitha_te_conversation", "\u0c00-\u0c7f"),
}


def language_of_request(words: str, guess: str) -> str:
    """The letters show the language better than the model does. Marathi is written like
    Hindi, so only there the model's guess decides."""
    for name, language in LANGUAGES.items():
        if language.letters and len(re.findall(f"[{language.letters}]", words)) >= 3:
            return name
    found = language_of(words)
    return "Marathi" if guess == "Marathi" and re.search(r"[\u0900-\u0963]{2}", words) else found


# Small counts in words, before "dozen" or "kilo".
A_FEW = {
    "half": 0.5, "aadha": 0.5, "आधा": 0.5, "dedh": 1.5, "डेढ़": 1.5, "dhai": 2.5, "ढाई": 2.5,
    "a": 1, "one": 1, "ek": 1, "एक": 1, "two": 2, "do": 2, "दो": 2, "three": 3, "teen": 3, "तीन": 3,
    "four": 4, "char": 4, "chaar": 4, "चार": 4, "five": 5, "paanch": 5, "panch": 5, "पाँच": 5,
    "पांच": 5, "six": 6, "chhe": 6, "che": 6, "छह": 6, "छः": 6, "seven": 7, "saat": 7, "सात": 7,
    "eight": 8, "aath": 8, "आठ": 8, "nine": 9, "nau": 9, "नौ": 9, "ten": 10, "das": 10, "दस": 10,
    "twelve": 12, "barah": 12, "बारह": 12, "twenty": 20, "bees": 20, "बीस": 20,
}  # fmt: skip
