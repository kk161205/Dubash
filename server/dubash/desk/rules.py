"""Chooses Dubash's next move. The first rule that applies wins."""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

MAX_PRICE_ASKS = 2
MAX_TERMS_ASKS = 1
MAX_REPEATS = 3


class Move(StrEnum):
    ASK_MISSING = "ASK_MISSING"
    REPEAT_BACK = "REPEAT_BACK"
    ASK_TERMS = "ASK_TERMS"
    MENTION_RIVAL = "MENTION_RIVAL"
    ASK_LOWER = "ASK_LOWER"
    HOLD = "HOLD"
    DECLINE = "DECLINE"


@dataclass(frozen=True)
class Limits:
    """What the user wants. Only the desk sees `max_price_paise`."""

    quantity: int
    needed_by: date
    max_price_paise: int


@dataclass(frozen=True)
class Offer:
    price_paise: int | None
    quantity: int | None
    delivery_date: date | None
    confirmed: bool = False
    final: bool = False

    @property
    def has_missing_terms(self) -> bool:
        return self.price_paise is None or self.quantity is None or self.delivery_date is None


@dataclass(frozen=True)
class Talk:
    """What Dubash has already asked in this conversation."""

    terms_asks: int = 0
    price_asks: int = 0
    lowest_rival_told: int | None = None


def next_move(limits: Limits, talk: Talk, offer: Offer, rival_paise: int | None) -> Move:
    if offer.has_missing_terms:
        return Move.ASK_MISSING
    if not offer.confirmed:
        return Move.REPEAT_BACK
    if offer.quantity < limits.quantity or offer.delivery_date > limits.needed_by:
        return Move.ASK_TERMS if talk.terms_asks < MAX_TERMS_ASKS else Move.DECLINE
    if (
        rival_paise is not None
        and rival_paise < offer.price_paise
        and (talk.lowest_rival_told is None or rival_paise < talk.lowest_rival_told)
    ):
        return Move.MENTION_RIVAL
    if not offer.final and talk.price_asks < MAX_PRICE_ASKS:
        return Move.ASK_LOWER
    if offer.price_paise <= limits.max_price_paise:
        return Move.HOLD
    return Move.DECLINE
