"""Finds the unit of an order in the user's own words: 10 kg of rice are not 10 pieces of rice.

A weight or a length can be the amount, as in "10 kg rice", or the size of one thing, as in "a
20 litre geyser". Code decides, and Dubash asks once if both are possible, as for paint.
"""

import re
from dataclasses import dataclass, replace

from ..desk.prices import NUMBER, numbers_said
from ..desk.units import UNITS, Unit
from ..languages import A_FEW
from ..numbers import with_digits

END = r"(?![\w\u0900-\u0dff])"
NUMBER_SAID = r"(?<![\d.,₹\w])(\d[\d,]*(?:\.\d+)?)"
RUPEES = r"(?:rupees?|rupay[ae]|rupiye|rs\.?|/-|रुपये|रुपए|रूपये)"
EVERY = r"(?:a|an|per|each|every|ek|har|prati|1|एक|हर|प्रति)"

# Sold loose, so a number before the unit is how much they want.
LOOSE = re.compile(
    r"\b(?:milk|oil|ghee|petrol|diesel|kerosene|juice|curd|cloth|fabric|wires?|cables?|pipes?|ropes?"
    r"|ribbons?|lace|chain|net(?:ting)?|hose|tarpaulin|sheeting|canvas)\b",
    re.IGNORECASE,
)
# The number before the unit is the size of one.
HAS_A_SIZE = re.compile(
    r"\b(?:geysers?|heaters?|bottles?|flasks?|cookers?|machines?|fridges?|refrigerators?|freezers?"
    r"|tanks?|tanki|cylinders?|dumb ?bells?|weights?|scales?|bags?|backpacks?|buckets?|jars?|jugs?"
    r"|kettles?|ovens?|microwaves?|grills?|coolers?|dustbins?|bins?|drums?|containers?|dispensers?"
    r"|purifiers?|kadhai|pots?|pans?|vessels?|ac|conditioners?|trucks?|jacks?|ladders?|tables?|desks?"
    r"|beds?|mattress(?:es)?|sofas?|cupboards?|almirahs?|wardrobes?|doors?|windows?|cars?|banners?"
    r"|boards?|tapes?|measures?|chairs?|racks?|shel(?:f|ves)|mixers?|grinders?|extinguishers?|bulbs?"
    r"|fans?|tvs?|televisions?|poles?|umbrellas?|rods?|aquariums?|cans?|cartons?|tubs?|mugs?)\s*$",
    re.IGNORECASE,
)
ONE_THING = re.compile(
    r"\b(?:can|cans|bucket|tin|drum|balti|dabba|dibba|size|single|first|one|1|ek|pehla)\b"
    r"|डिब्ब|बाल्टी|कैन|ड्रम|पहल|(?<![\u0900-\u0963])एक",
    re.IGNORECASE,
)
IN_ALL = re.compile(
    r"\b(?:in all|total|altogether|loose|kul|second|smaller|khul[ae])\b|कुल|दूसर|खुल|मिलाकर",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Amount:
    quantity: int
    unit: Unit | None
    # "20 litre", if that is the size of one.
    size: str = ""
    # Both readings are possible, and the user has not been asked yet.
    unclear: bool = False
    # They answered that it is one can of that size.
    can: bool = False


def _said_by_user(words: str) -> str:
    return "\n".join(line for line in words.split("\n") if not line.startswith("Dubash asked:"))


def _in_digits(text: str) -> str:
    """ "Das kilo" is "10 kilo", and "dhai kilo" is "2.5 kilo"."""
    names = "|".join(unit.said for unit in UNITS)
    # "A set of 6 glasses" are six glasses.
    return re.sub(
        rf"(?<![\w\u0900-\u0963])({'|'.join(A_FEW)})\s+(?=(?:{names}){END}(?!\s+of\s+\d))",
        lambda one: f"{A_FEW[one[1].lower()]:g} ",
        text,
        flags=re.IGNORECASE,
    )


def _per(unit: Unit) -> re.Pattern[str]:
    number = r"(\d[\d,]*(?:\.\d+)?)"
    return re.compile(
        rf"{number}\s*(?:{RUPEES})?\s*(?:{EVERY}\s+|/\s*)(?:{unit.said}){END}"
        rf"|(?:₹|\brs\.?)\s*{number}\s*(?:{unit.said}){END}"
        rf"|{number}\s*{RUPEES}\s*(?:{unit.said}){END}"
        rf"|(?<![\w\u0900-\u0963]){EVERY}\s+(?:{unit.said})\s*(?:ka|ke|ki|का|के|की|for|at|is)?"
        rf"\s*(?:₹|\brs\.?)?\s*{number}",
        re.IGNORECASE,
    )


def _prices(words: str) -> tuple[list[tuple[float, Unit]], str]:
    """Each "120 per kg", and the words without them."""
    text, found = _in_digits(with_digits(_said_by_user(words))), []
    for unit in UNITS:
        pattern = _per(unit)
        for one in pattern.finditer(text):
            number = next(filter(None, one.groups()))
            found.append((one.start(), float(number.replace(",", "")), unit))
        text = pattern.sub(lambda one: " " * len(one[0]), text)
    return [(price, unit) for _, price, unit in sorted(found, key=lambda one: one[0])], text


def price_per_unit(words: str, item: str | None) -> float | None:
    """The price in "120 per kg" for one unit of the item, or for all of a "2.5 kg" lot."""
    prices, _ = _prices(words)
    if not prices or not item:
        return None
    price, named = prices[-1]
    # "kg of rice", or "2.5 kg rice", which is one lot.
    lot = re.match(r"(\d+(?:\.\d+)?)\s+", item)
    rest = item[lot.end() :] if lot else item
    for unit in UNITS:
        if re.match(rf"(?:{unit.said}){END}", rest, re.IGNORECASE):
            if unit.measure != named.measure or (not unit.measure and unit is not named):
                return None
            return price * unit.size / named.size * (float(lot[1]) if lot else 1)
    return None


def _latest(found: list[tuple[int, str, Unit]], quantity: int | None) -> tuple[str, Unit]:
    same = [one for one in found if one[1] == str(quantity)]
    _, number, unit = (same or found)[-1]
    return number, unit


def _find(text: str, *, measures: bool) -> list[tuple[int, str, Unit]]:
    size = (
        r"(?:\d[\d.]*\s*(?:kgs?|kilo|lit(?:re|er)s?|grams?|gm|ml|किलो|लीटर|ग्राम)\s+"
        r"(?:(?:ke|ki|wale|wali|के|की|वाले|वाली) )?)?"
    )
    found, taken = [], []
    for unit in UNITS:
        if bool(unit.measure) is not measures:
            continue
        between = r"\s*-?\s*" if measures else rf"\s+{size}"
        for one in re.finditer(
            rf"(?<!\bin )(?<!\bin a ){NUMBER_SAID}{between}(?:{unit.said}){END}",
            text,
            re.IGNORECASE,
        ):
            if not any(start < one.end() and one.start() < end for start, end in taken):
                taken.append(one.span())
                found.append((one.start(), one[1].replace(",", ""), unit))
    return sorted(found, key=lambda one: one[0])


def bare(item: str) -> str:
    """The thing itself: "basmati rice" for "10 kg of basmati rice" and "bags of cement"."""
    names = "|".join(unit.said for unit in UNITS)
    start = re.compile(
        rf"^(?:\d[\d.,]*\s*-?\s*)?(?:{names}){END}(?:\s+(?:of|ka|ke|ki|का|के|की)\s+|\s+)(?=\S)",
        re.IGNORECASE,
    )
    while (less := start.sub("", item, count=1)) != item:
        item = less
    return item.strip()


def _ends_with(item: str, unit: Unit) -> bool:
    return bool(re.search(rf"(?:^|\s)(?:{unit.said})$", item, re.IGNORECASE))


def amount_said(words: str, item: str | None, quantity: int | None) -> Amount | None:
    """What the words say about the unit, or None if they want pieces."""
    if not item:
        return None
    prices, text = _prices(words)
    thing = bare(item)
    if held := _find(text, measures=False):
        number, unit = _latest(held, quantity)
        sizes = _find(text, measures=True)
        if number.isdigit() and int(number) and thing and not _ends_with(thing, unit):
            size = f"{sizes[-1][1]} {sizes[-1][2].one}" if len(sizes) == 1 else ""
            return Amount(int(number), unit, size)
        return None  # "40 cotton bags" and "3 gift boxes" are things.
    found = _find(text, measures=True)
    if not found:
        return None
    number, unit = _latest(found, quantity)
    if not thing or re.fullmatch(unit.said, thing, re.IGNORECASE):
        return None
    left = text
    for start, _, _ in reversed(found):
        left = left[:start] + NUMBER.sub(" ", left[start:], count=1)
    if quantity and quantity > 1 and str(quantity) != number and quantity in numbers_said(left):
        return None  # "50 steel bottles of 1 litre".
    size = Amount(1, None, f"{number} {unit.one}")
    if not number.isdigit() or not int(number):
        return size  # 2.5 kg are one lot.
    amount = Amount(int(number), unit)
    if any(priced.measure == unit.measure and priced is not unit for _, priced in prices):
        # "500 gram at 400 per kilo" is one lot of 500 grams.
        return size if unit.size < 1 else amount
    if prices or unit.measure == "area":
        return amount
    if unit.one == "gram" or HAS_A_SIZE.search(thing):
        return size
    if LOOSE.search(thing) or unit.measure == "weight" or unit.one == "metre":
        return amount
    if unit.one == "foot":
        return size
    # "20 litre paint" may be one can of 20 litres, or 20 litres in all.
    asked = f"{number} {unit.many} in all"
    question = re.search(rf"^Dubash asked:.*{asked}.*$", words, re.MULTILINE)
    if not question and not IN_ALL.search(text):
        return Amount(1, None, f"{number} {unit.one}", unclear=True)
    answered = _said_by_user(words[question.end() :]) if question else text
    if IN_ALL.search(answered) and not ONE_THING.search(answered):
        return amount
    return replace(size, can=True)


def with_unit(item: str, amount: Amount, spoken: str | None) -> tuple[str, str | None]:
    """The item in English, and in the user's own words, with the unit or the size in front."""
    thing, size = bare(item), amount.size
    if size and re.search(rf"(?<!\d){re.escape(size.split()[0])}(?!\d)", thing):
        size = ""
    can = "can of" if amount.can else None
    english = " ".join(filter(None, (size, can, thing)))
    own = bare(re.sub(r"\d[\d.,]*\s*", "", spoken or "")).strip()
    hindi = bool(re.search(r"[\u0900-\u0963]", own))
    if amount.size:
        number, name = amount.size.split(" ", 1)
        unit = next(one for one in UNITS if one.one == name)
        own = own and f"{number} {unit.hindi if hindi else unit.one} {own}"
        if own and amount.can:
            own = own.replace(unit.hindi, f"{unit.hindi} का डिब्बा", 1) if hindi else english
    if amount.unit:
        english = f"{amount.unit.many} of {english}"
        own = own and (f"{amount.unit.hindi} {own}" if hindi else f"{amount.unit.many} of {own}")
    return english, own or None
