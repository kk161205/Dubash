"""Prices of common things, read on Indian sites, so that a guess does not change with the words.

A model guessed 1,600, 2,800 and 5,000 for the same mixer on one evening. The table is asked
first, and the model only about things that are not in it.
"""

import csv
import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path

TABLE = Path(__file__).with_name("common_prices.csv")
# These make a thing cost something else, so its row does not count.
ANOTHER_KIND = set(
    "used second secondhand old refurbished antique wooden leather gold silver designer industrial "
    "commercial luxury premium imported gaming mini toy kid baby rent rental part spare pro plus "
    "ultra max e air dozen set box pack packet carton pair cement concrete audio sound hand "
    "bldc dj deep fire electric solar gas window portable king size silk excavator paint car "
    "laptop refill samsung vivo oppo oneplus realme redmi motorola nothing pixel".split()
)
# These say nothing about the price that the number and the thing do not say.
NO_MEANING = set(
    "a an the one new piece pieces good nice comfortable ordinary simple normal watt w and repair "
    "home house please litre liter l kg kilo inch ton mm gb star seater "
    "white black blue red green grey gray brown yellow pink".split()
)
# "A cover for an iPhone" is a cover. "A chair without arms" is a chair.
WHAT_COMES_BEFORE = re.compile(r"\b(?:for|of|with|without|in|from|under|to)\b")


@dataclass(frozen=True)
class Row:
    item: str
    choices: tuple[frozenset[str], ...]
    sizes: frozenset[str]
    job: str
    low: float
    high: float
    cheapest: float


def in_order(text: str) -> list[str]:
    """The words that matter, in the singular. "750W" gives "750"."""
    text = re.sub(r"(?<=\d)(?=[a-z])", " ", text.lower())
    words = (
        word.removesuffix("s") if len(word) > 3 else word for word in re.findall(r"[^\W_]+", text)
    )
    return [word for word in words if word not in NO_MEANING]


def words_of(text: str) -> frozenset[str]:
    return frozenset(in_order(text))


@cache
def rows() -> tuple[Row, ...]:
    with TABLE.open(encoding="utf-8", newline="") as file:
        return tuple(
            Row(
                line["item"],
                tuple(words_of(one) for one in line["words"].split("|")),
                words_of(line["sizes"]),
                line["job"],
                float(line["low"]),
                float(line["high"]),
                float(line["cheapest"] or line["low"]),
            )
            for line in csv.DictReader(file)
        )


def find(job: str, item: str, facts: Iterable[str] = ()) -> Row | None:
    """The row that says most about this thing, or None if the table may be wrong about it."""
    named = words_of(item)
    words = named | words_of(" ".join(facts))
    best, choice = None, frozenset()
    for row in rows():
        for one in row.choices:
            if row.job == job and one <= words and len(one) > len(choice):
                best, choice = row, one
    if best is None:
        return None
    left = words - choice
    if left & ANOTHER_KIND:
        return None
    if any(word.isdigit() for word in (left & named) - best.sizes):
        return None  # A 60 inch one costs far more than the usual size.
    thing = [word for word in in_order(WHAT_COMES_BEFORE.split(item.lower())[0]) if word.isalpha()]
    if job == "buy" and (not thing or thing[-1] not in choice):
        return None  # "iPhone 16 cover" and "laptop bag" are not a phone and a laptop.
    return best
