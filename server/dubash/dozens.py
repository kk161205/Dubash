"""Prices for a dozen. "90 a dozen" is never the price of one piece."""

import re

from .languages import A_FEW
from .numbers import with_digits

DOZEN = r"(?:dozens?|darjan|दर्जन|डज़न|डजन)"
RUPEES_WORD = r"(?:rupees?|rupay[ae]|rupiye|rs\.?|रुपये|रुपए|रूपये)"
A_PRICE = r"(\d[\d,]*(?:\.\d+)?)"
# "90 a dozen", "90 rupaye darjan", "90/dozen" and "a dozen for 90".
PER_DOZEN = re.compile(
    rf"(?:₹|rs\.?)\s*{A_PRICE}\s*(?:(?:a|per|each|ek|prati|har|प्रति|हर|एक|for a)\s+|/\s*)?{DOZEN}"
    rf"|{A_PRICE}\s*(?:{RUPEES_WORD}\s*(?:(?:a|per|each|ek|prati|har|प्रति|हर|एक|for a)\s+|/\s*)?"
    rf"|(?:a|per|each|ek|prati|har|प्रति|हर|एक|for a)\s+|/\s*){DOZEN}"
    rf"|{A_PRICE}\s*{DOZEN}\s*(?:se|max|tak|से|तक)"
    rf"|(?<![\w\u0900-\u0963])(?:(?:a|per|each|every|ek|prati|har|प्रति|हर|एक)\s+)?{DOZEN}\s*"
    rf"(?:ka|ke|का|के|for|at|is)\s*(?:₹|rs\.?)?\s*{A_PRICE}",
    re.IGNORECASE,
)
# What a shop says: "ek dozen 5160 last", "2 दर्जन का 10,320" and "5160 ka ek dozen".
HOW_MANY = rf"(?:(\d+|a|an|per|har|prati|हर|प्रति|{'|'.join(A_FEW)})\s+)?"
SHOP_DOZEN = re.compile(
    rf"(?<![\w\u0900-\u0963.,]){HOW_MANY}{DOZEN}\s*(?:(?:ka|ke|ki|का|के|की|for|at|is|costs?|rate|price"
    rf"|daam|bhaa?v|दाम|भाव|रेट|मतलब|matlab|=|:|,)\s*)*(?:₹|rs\.?)?\s*{A_PRICE}"
    r"(?![\d,]*\d)(?!\s*(?:pieces?|pcs?|पीस|dozen|darjan|दर्जन|%|percent|days?|din|दिन)"
    r"|\s*(?:/-|rupees?|rs|रुपये|रुपए)?\s*(?:each|per piece|apiece|ek ka|एक का|का एक))"
    rf"|(?<![\d.,]){A_PRICE}\s*(?:/-)?\s*(?:{RUPEES_WORD}\s*)?(?:(?:ka|ke|का|के|for|per|/)\s*)"
    rf"{HOW_MANY}{DOZEN}",
    re.IGNORECASE,
)
SO_MANY = re.compile(rf"(?<![\w\u0900-\u0963.,])(\d+|{'|'.join(A_FEW)})\s+{DOZEN}", re.IGNORECASE)
BY_THE_DOZEN = re.compile(
    rf"\b(?:only|sirf|by the)\s+(?:in |by )?{DOZEN}|\b{DOZEN}\s+(?:only|ke hisaa?b|mein hi|me hi)"
    rf"|(?:सिर्फ़|सिर्फ|केवल)\s+{DOZEN}|{DOZEN}\s+(?:के हिसाब|में ही)",
    re.IGNORECASE,
)


def _rupees(amount: str) -> float:
    return float(amount.replace(",", ""))


def _count(word: str) -> float:
    return float(word) if word[:1].isdigit() else A_FEW.get(word.lower(), 1)


def price_of_a_dozen(words: str) -> float | None:
    found = PER_DOZEN.findall(with_digits(words))
    # The latest one counts, because people change their mind.
    return _rupees(next(filter(None, found[-1]))) if found else None


def one_of_a_dozen(words: str) -> int | None:
    """What one piece costs, in paise, if a shop named a price by the dozen."""
    text = with_digits(words)
    if found := list(SHOP_DOZEN.finditer(text)):
        many, after, before, count = found[-1].groups()
        dozens = _count(many or count or "1")
        return round(_rupees(after or before) * 100 / 12 / dozens) if dozens else None
    dozen = price_of_a_dozen(text)
    return round(dozen * 100 / 12) if dozen else None


def pieces_in_dozens(words: str) -> str:
    """ "2 dozen" as "24 pieces", so that a number of dozens is not read as one of pieces."""
    return SO_MANY.sub(lambda found: f"{_count(found[1]) * 12:g} pieces", words)
