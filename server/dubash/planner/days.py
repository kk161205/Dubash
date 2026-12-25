"""Works out "within a week" and "by Friday" in code, because the model sometimes counts wrongly."""

import re
import unicodedata
from datetime import date, timedelta

COUNTS = {
    "a": 1,
    "one": 1,
    "ek": 1,
    "एक": 1,
    "two": 2,
    "do": 2,
    "दो": 2,
    "three": 3,
    "teen": 3,
    "तीन": 3,
    "four": 4,
    "chaar": 4,
    "char": 4,
    "चार": 4,
    "five": 5,
    "paanch": 5,
    "panch": 5,
    "पाँच": 5,
    "पांच": 5,
    "six": 6,
    "chhah": 6,
    "छह": 6,
    "छः": 6,
    "seven": 7,
    "saat": 7,
    "सात": 7,
    "eight": 8,
    "aath": 8,
    "आठ": 8,
    "nine": 9,
    "nau": 9,
    "नौ": 9,
    "ten": 10,
    "das": 10,
    "दस": 10,
    "fifteen": 15,
    "pandrah": 15,
    "पंद्रह": 15,
    "पन्द्रह": 15,
}
COUNT = rf"(?<![\w\u0900-\u097f])(\d{{1,3}}|{'|'.join(sorted(COUNTS, key=len, reverse=True))})"
WEEK = r"(?:weeks?|haft[ea]|हफ\u093c?्त[ेाों]+|सप्ताह)"
DAY = r"(?:days?|din|दिनों|दिन)"
UNIT = rf"\s+(?:({WEEK})|{DAY})"
WITHIN = [
    re.compile(rf"\b(?:within|in)(?: the)?(?: next)?\s+{COUNT}{UNIT}(?![\w\u0900-\u097f])", re.I),
    re.compile(
        rf"{COUNT}{UNIT}\s+(?:(?:के|ke)\s+)?(?:अंदर|अन्दर|भीतर|में|andar|bhitar|mein|me)"
        r"(?![\w\u0900-\u097f])",
        re.I,
    ),
]


WEEKDAYS = [
    r"monday|somvaar|somwar|सोमवार",
    r"tuesday|mangalvaar|mangalwar|मंगलवार",
    r"wednesday|budhvaar|budhwar|बुधवार",
    r"thursday|guruvaar|guruwar|गुरुवार|गुरूवार|बृहस्पतिवार",
    r"friday|shukravaar|shukrawar|शुक्रवार",
    r"saturday|shanivaar|shaniwar|शनिवार",
    r"sunday|ravivaar|raviwar|itvaar|itwar|रविवार|इतवार",
]
BY_WEEKDAY = [
    re.compile(rf"\b(?:by|before)\s+(?:{names})\b|(?:{names})\s+(?:तक|tak|se pehle|से पहले)", re.I)
    for names in WEEKDAYS
]


def day_within(words: str, today: date) -> date | None:
    """The last day of "within 5 days", "एक हफ़्ते में" or "by Friday", or None if nothing like
    it was said. "By Friday", said on a Friday, means the next one."""
    words = unicodedata.normalize("NFC", words)
    for pattern in WITHIN:
        found = pattern.search(words)
        if found:
            count = found[1].lower()
            number = int(count) if count.isdecimal() else COUNTS[count]
            return today + timedelta(days=number * (7 if found[2] else 1))
    for weekday, pattern in enumerate(BY_WEEKDAY):
        if pattern.search(words):
            return today + timedelta(days=(weekday - today.weekday() - 1) % 7 + 1)
    return None
