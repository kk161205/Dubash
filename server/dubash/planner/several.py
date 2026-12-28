"""Two things in one request: "1000 bricks and 10 bags of cement, 15,000 in total".

Dubash does one job at a time. It starts with the first thing, says so, and offers the others
when that job is over.
"""

import re

from ..desk.prices import NUMBER
from ..numbers import with_digits

JOINS = r"(?:and|aur|or|plus|tatha|और|तथा|व|also|bhi|भी|&|\+)"
EACH = re.compile(
    r"\b(?:each|per|apiece|har|for one|ek (?:ka|ke|ki))\b|/\s*[a-z]"
    r"|प्रति|(?<![\u0900-\u0963])हर|एक (?:का|के|की)",
    re.IGNORECASE,
)
TOGETHER = re.compile(
    r"\b(?:total|in all|altogether|together|both|dono\w*|kul|sab)\b|कुल|दोनों|सब|मिलाकर|टोटल",
    re.IGNORECASE,
)
CUE_BEFORE = (
    r"(?:max(?:imum)?|at most|under|upto|up to|within|budget(?: of)?|limit(?: of)?"
    r"|total(?: of)?|₹|rs\.?)"
)
CUE_AFTER = (
    r"(?:rupees?|rupay[ae]|rs\b\.?|/-|(?:in )?total|in all|altogether|together|kul|tak|max|for both"
    r"|dono ka|रुपये|रुपए|कुल|तक|मिलाकर|दोनों का)"
)
# A number is the price only with one of these words, because "1000 bricks" looks like one.
A_PRICE = re.compile(
    rf"[,\s]*(?:(?<!\w){CUE_BEFORE}\s*)+(\d[\d,]*(?:\.\d+)?)(?:\s*{CUE_AFTER})*"
    rf"|[,\s]*(?<![\d.,])(\d[\d,]*(?:\.\d+)?)(?:\s*{CUE_AFTER})+",
    re.IGNORECASE,
)


def split(words: str, others: list[str]) -> tuple[str, list[str]] | None:
    """The request without the other things, and those things. None if they are not in the words."""
    rest, found = words, []
    for other in others:
        phrase = other.strip(" ,.।")
        at = rest.lower().find(phrase.lower()) if phrase else -1
        if at < 0:
            return None
        found.append(rest[at : at + len(phrase)])
        before = re.sub(rf"(?:[\s,]|(?<!\w){JOINS}(?!\w))+$", "", rest[:at])
        after = rest[at + len(phrase) :]
        if not before.strip() or before.endswith(("User:", "\n")):
            after = re.sub(rf"^(?:[\s,]|(?<!\w){JOINS}(?!\w))+", "", after)
        rest = f"{before} {after.lstrip()}" if after[:1] not in ",.।" else f"{before}{after}"
    if not NUMBER.search(rest) and not re.search(r"[^\W\d_]{3}", rest):
        return None
    return rest.strip(), found


def without_shared_price(words: str, request: str) -> str:
    """One price for everything together says nothing about the first thing alone."""
    if EACH.search(request):
        return words
    prices = [found[1] or found[2] for found in A_PRICE.finditer(with_digits(request))]
    if len(prices) != 1 and not TOGETHER.search(request):
        return words
    return A_PRICE.sub("", with_digits(words)).strip()


SIZES = r"(?:xxxl|xxl|xl|xs|[sml]|small|medium|large|extra large|स्मॉल|मीडियम|लार्ज)"
COLOURS = (
    r"(?:red|blue|green|black|white|yellow|grey|gray|brown|pink|orange|maroon|navy|beige|golden|silver"
    r"|laal|neel[aei]|hara|hari|hare|kaal[aei]|safed|peel[aei])"
)
PART = re.compile(
    rf"(?<![\d.,₹\w])\d+\s+(?:(?:pieces?|pcs|of|in|are)\s+)*(?:(?:size|साइज़|साइज)\s+(?:{SIZES}|\d{{2}})"
    rf"|{SIZES}(?:\s+size)?|{COLOURS})(?![\w\u0900-\u0963])",
    re.IGNORECASE,
)


def parts_of(words: str, quantity: int | None) -> tuple[str, int | None]:
    """ "15 size M, 15 size L" of 30 uniforms, and how many that makes."""
    text = with_digits(words)
    parts = list(dict.fromkeys(re.sub(r"\s+", " ", one[0]).strip() for one in PART.finditer(text)))
    counts = [int(part.split()[0]) for part in parts]
    total = sum(counts)
    if len(parts) < 2 or (quantity not in (None, total, *counts)):
        return "", quantity  # The numbers do not fit together, so nothing is claimed.
    return ", ".join(parts), total
