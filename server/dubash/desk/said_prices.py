"""Which of several numbers is the price of one, in the ways that shops really say it.

"440 hai, GST ke saath 519", "50 pe 450, 100 pe 420", "500 pe 10% discount". All of these work on
words in which every price already has its "₹".
"""

import re

GST = r"(?:gst|tax|जीएसटी|टैक्स)"
PRICE = r"₹(\d[\d,]*(?:\.\d+)?)"
# Up to a few words, but nothing beyond a comma or another number.
NEAR_BY = r"[^\d₹,.।!?]{0,30}?"
WITH = (
    r"(?:(?:ke|के)\s+(?:saa?th|साथ)|mila ?(?:ke|kar)|laga ?(?:ke|kar)|jod ?(?:ke|kar)"
    r"|add (?:karke|kar ke)"
    r"|samet|shamil|included|मिला ?(?:के|कर)|लगा ?(?:के|कर)|जोड़ ?(?:के|कर)|समेत|शामिल)"
)
WITH_GST = (
    rf"(?:\b(?:with|including|incl\.?|after|inclusive of)\s+(?:the\s+)?{GST}|{GST}\s+{WITH})"
    r"(?!\s*(?:bill|बिल))"
)
GST_THEN_PRICE = re.compile(rf"{WITH_GST}{NEAR_BY}{PRICE}", re.IGNORECASE)
PRICE_THEN_GST = re.compile(rf"{PRICE}[^\d₹,.।!?]{{0,14}}?{WITH_GST}", re.IGNORECASE)
RATES = (5, 12, 18, 28, 40)
PIECES = r"(?:pieces?|pcs?|peace|nag|units?|chairs?|kursi\w*|पीस|नग|कुर्सि\S*)"
FROM_SO_MANY = re.compile(
    rf"(?<![\d,.])₹?(\d+)\s*(?:{PIECES}\s*)?"
    r"(?:pe|par|ke liye|or more|\+|(?:se|ke) (?:upar|zyada)"
    r"|(?:loge|lo|le|lenge|len[ae]) (?:to|toh|pe|par)"
    r"|पर|पे|के लिए|से ऊपर"
    r"|(?:लोगे|लो|लेंगे|लेने) (?:तो|पर|पे))"
    rf"\s+(?:(?:to|toh|तो|ka|का|rate|at)\s+)*{PRICE}"
    rf"|{PRICE}\s*(?:rupees\s+)?(?:each\s+)?(?:for|if you (?:take|buy|order)"
    r"|agar|अगर)\s+₹?(\d+)(?!\s*%)"
    rf"(?:\s*{PIECES})?",
    re.IGNORECASE,
)
CUT = r"(?:discount|off|less|kam|chhoot|chhut|डिस्काउंट|छूट|कम|ऑफ)"
PERCENT = r"(\d{1,2}(?:\.\d+)?)\s*(?:%|percent|per cent|परसेंट|प्रतिशत)"
DISCOUNT = re.compile(
    rf"{PERCENT}\s*{CUT}[^\d₹,.।!?]{{0,20}}?\s(?:on|pe|par|पर|पे)\s+(?:the\s+)?{PRICE}"
    rf"|{PRICE}\s*(?:less|minus|par|pe|mein|me|se|पर|पे|में|से)\s+{PERCENT}"
    rf"(?:\s*(?:ka |का )?{CUT})?"
    rf"|{PRICE}\s*(?:par |pe |on |पर |पे )?{PERCENT}\s*(?:ka |का )?{CUT}"
    rf"|{PRICE}\s+(?:par|pe|on|पर|पे)\s+{PERCENT}"
    rf"|{PERCENT}\s*{CUT}[^\d₹,.।!?]{{0,20}}?\s{PRICE}\s+(?:par|pe|पर|पे)(?![\w\u0900-\u0963])",
    re.IGNORECASE,
)
ONLY_FOR_SOME = re.compile(r"cash|advance|upi|online|कैश|नकद|एडवांस", re.IGNORECASE)


def _paise(rupees: str) -> int:
    return round(float(rupees.replace(",", "")) * 100)


def _all(text: str) -> set[int]:
    return {_paise(one) for one in re.findall(PRICE, text)}


def _rate(plain: int, full: int) -> float:
    percent = (full / plain - 1) * 100
    return next((one for one in RATES if abs(percent - one) <= 0.7), round(percent, 1))


def gst_apart(text: str, saved: int | None = None) -> tuple[int, float] | None:
    """The price without GST and the rate, from "440 hai, GST ke saath 519 ho jayega".

    `saved` is the shop's earlier price, for "GST ke saath 519" as an answer to a question."""
    with_gst = {
        _paise(one[1])
        for pattern in (GST_THEN_PRICE, PRICE_THEN_GST)
        for one in pattern.finditer(text)
    }
    prices = _all(text)
    if not with_gst or not prices or len(prices) > 2:
        return None
    full = max(prices)
    if full not in with_gst:
        return None
    if len(prices) == 2:
        plain = min(prices)
        return (plain, _rate(plain, full)) if 1.02 <= full / plain <= 1.45 else None
    if saved and full > saved and _rate(saved, full) in RATES:
        return saved, _rate(saved, full)
    return None


def price_for(text: str, quantity: int, near: int) -> tuple[bool, int | None]:
    """Whether the prices hang on the size of the order, and the one for this order, if any."""
    steps: dict[int, int] = {}
    for found in FROM_SO_MANY.finditer(text):
        count, price = int(found[1] or found[4]), _paise(found[2] or found[3])
        if count > 1 and near / 5 <= price <= near * 5:
            steps[count] = price
    if not steps:
        return False, None
    if fits := [count for count in steps if count <= quantity]:
        return True, steps[max(fits)]
    # "480, but 100 loge to 420" still names a price for this order.
    left = _all(text) - set(steps.values()) - {count * 100 for count in steps}
    return (True, None) if not left else (len(left) == 1, min(left))


def after_discount(text: str) -> int | None:
    """450 for "500 pe 10% discount", if everybody gets it."""
    found = list(DISCOUNT.finditer(text))
    if len(found) != 1 or len(_all(text)) != 1 or ONLY_FOR_SOME.search(text):
        return None
    groups = found[0].groups()
    percent = next(groups[at] for at in (0, 3, 5, 7, 8) if groups[at])
    price = _paise(next(groups[at] for at in (1, 2, 4, 6, 9) if groups[at]))
    return round(price * (1 - float(percent) / 100))


_RUPEES = r"(?:\s*(?:/-|rupees?|rupay[ae]|rs\.?|रुपये|रुपए|रुपया))?"
_LESS = r"(?:less|off|discount|kam|cheaper|chhoot|chhut|कम|छूट|डिस्काउंट)(?![\w\u0900-\u0963])"
# "20 rupaye aur kam kar dunga" and "discount of 20". "450 se kam nahi" names no cut.
CUT_BY = re.compile(
    rf"(?<![\d,.])₹?(\d[\d,]*(?:\.\d+)?)(%| percent| परसेंट| प्रतिशत)?{_RUPEES}\s*"
    rf"(?:(?:aur|more|extra|ka|और|का)\s+)*{_LESS}(?!\s*(?:se|से)\s)"
    r"|(?:discount|chhoot|छूट|reduce\w*|less|minus)\s+(?:(?:it|of|by|another)\s+)*₹?(\d[\d,]*)(?!\s*%)(?![\d,.])",
    re.IGNORECASE,
)
FROM_THERE = re.compile(
    r"\s*(?:rupees\s+)?(?:pe|par|mein|mein se|me|se|पर|पे|में|से|less|minus)?\s*$", re.IGNORECASE
)
NO_CUT = re.compile(
    r"[^,.।!?]*(?<![\w\u0900-\u0963])(?:nahi\w*|not|no|can.?t|cannot|नहीं|नही)(?![\w\u0900-\u0963])",
    re.IGNORECASE,
)
# "50 rupaye ka farak padega" names a difference, and nobody knows from what.
DIFFERENCE = re.compile(
    rf"₹?(\d[\d,]*){_RUPEES}\s*(?:ka|का|ki|की)\s+(?:farak|fark|antar|difference|फ़र्क|फर्क|अंतर)",
    re.IGNORECASE,
)


def cut_from(text: str, known: int | None) -> tuple[bool, int | None, set[int]]:
    """For "20 rupees less": that a cut was named, the price after it, and what is no price.

    `known` is the price that this shop gave before."""
    no_prices = {_paise(one[1]) for one in DIFFERENCE.finditer(text)}
    found = CUT_BY.search(text)
    if not found:
        return bool(no_prices), None, no_prices
    amount, percent = found[1] or found[3], found[2]
    cut = _paise(amount)
    before = re.search(rf"{PRICE}([^₹]*)$", text[: found.start()])
    base = known
    along = not text[: found.start()].rstrip().endswith((",", ".", "।"))
    if before and along and FROM_THERE.fullmatch(before[2]):
        base = _paise(before[1])  # "500 se 20 kam"
    if (percent and float(amount) >= 60) or (not percent and base and cut > base * 0.5):
        return bool(no_prices), None, no_prices  # "440 kam karke" is a price.
    if not percent:
        no_prices |= {cut}
    others = _all(text) - no_prices - ({base} if before and base != known else set())
    refused = NO_CUT.match(text, found.start()) or ONLY_FOR_SOME.search(text)
    if others or refused or not base or text.rstrip().endswith("?"):
        return True, None, no_prices
    named = {
        _paise(one)
        for one in re.findall(r"(?<![\d.,₹])\d[\d,]*(?:\.\d+)?", text[found.end() :])
        if base * 0.5 <= _paise(one) < base
    }
    if len(named) == 1:
        return True, named.pop(), no_prices  # "10 rupaye aur kam, 430" names it in full.
    return True, round(base * (1 - float(amount) / 100) if percent else base - cut), no_prices
