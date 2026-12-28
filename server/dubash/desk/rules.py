"""Chooses Dubash's next move. The first rule that applies wins.

A bargain comes first: Dubash asks for less from the first price on, and only the last
price is repeated back and confirmed.
"""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from .terms import Needs

# Once without a price, once with one, then once for the last price. Twice for that would be rude.
MAX_PRICE_ASKS = 3
# After two requests at the same price, the supplier has made up its mind.
MAX_ASKS_AT_ONE_PRICE = 2
# The first request is open and leaves the number to them: a named price is often all that they
# give, or an insult. If they come down a little, the second one names a share of their new price.
COUNTER_SHARES = (90, 95)
MAX_TERMS_ASKS = 1
# GST, delivery and the needs: once after the first price, and once more for what is left.
MAX_DETAIL_ASKS = 2
MAX_REPEATS = 3


class Move(StrEnum):
    ASK_MISSING = "ASK_MISSING"
    REPEAT_BACK = "REPEAT_BACK"
    ASK_TERMS = "ASK_TERMS"
    ASK_DETAILS = "ASK_DETAILS"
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
    needs: Needs = Needs()


@dataclass(frozen=True)
class Offer:
    price_paise: int | None
    quantity: int | None
    delivery_date: date | None
    confirmed: bool = False
    final: bool = False
    # One piece with GST and delivery, if that is known to be more.
    all_in_paise: int | None = None
    # Something that the user will not do without is missing, or was not answered.
    lacks_need: bool = False
    # GST, delivery or a need that nobody has answered yet.
    open_questions: int = 0
    # The smallest order that they take, if the user wants fewer.
    least: int = 0

    @property
    def has_missing_terms(self) -> bool:
        return self.price_paise is None or self.quantity is None or self.delivery_date is None


@dataclass(frozen=True)
class Talk:
    """What Dubash has already asked in this conversation."""

    terms_asks: int = 0
    price_asks: int = 0
    lowest_rival_told: int | None = None
    # How often Dubash has asked for less than the price that is offered now.
    asks_at_this_price: int = 0
    # The supplier's price each time that Dubash asked for less, oldest first.
    asked_at: tuple[int, ...] = ()
    # How often Dubash has asked about GST, delivery and the needs.
    detail_asks: int = 0
    # They are in a hurry or annoyed, and how often Dubash asked for less since it heard that.
    impatient: bool = False
    asks_since_impatient: int = 0
    # "If you have a better price, tell me."
    wants_rival: bool = False


def counter_price(price_paise: int, asked_at: tuple[int, ...] = ()) -> int | None:
    """The price Dubash names next, or None to ask for the last price instead.

    It comes only from the supplier's own price. It must never depend on the user's
    limit, because the supplier hears it.
    """
    asks = len(asked_at)
    if asks >= len(COUNTER_SHARES):
        return None
    if asks:
        named = counter_price(asked_at[-1], asked_at[:-1])
        if named is None or price_paise <= named:
            # They agreed to the price that Dubash named, so naming a lower one would be unfair.
            # Their own last price may still be lower.
            return None
        if price_paise >= asked_at[-1]:
            # They refused. One more named price wins little and makes more of them hang up.
            return None
    step = 1000 if price_paise >= 20000 else 100
    counter = (price_paise * COUNTER_SHARES[asks] + step * 50) // (step * 100) * step
    # Never name a price as high as one that they already gave in this talk.
    return counter if 0 < counter < min(price_paise, *asked_at, price_paise) else None


def is_open_request(asked_at: tuple[int, ...]) -> bool:
    """The first request names no price."""
    return not asked_at


def still_bargaining(talk: Talk, offer: Offer) -> bool:
    if offer.final or offer.confirmed:
        return False
    if talk.asked_at and counter_price(talk.asked_at[-1], talk.asked_at[:-1]) is None:
        # They were already asked for their last price.
        return False
    if talk.impatient:
        # One kind question for the last price. More would make them hang up.
        return not talk.asks_since_impatient
    return talk.price_asks < MAX_PRICE_ASKS and talk.asks_at_this_price < MAX_ASKS_AT_ONE_PRICE


def has_bad_terms(limits: Limits, offer: Offer) -> bool:
    return (
        bool(offer.least)
        or (offer.quantity is not None and offer.quantity < limits.quantity)
        or (offer.delivery_date is not None and offer.delivery_date > limits.needed_by)
    )


def next_move(limits: Limits, talk: Talk, offer: Offer, rival_paise: int | None) -> Move:
    if offer.price_paise is None:
        return Move.ASK_MISSING
    bad_terms = has_bad_terms(limits, offer)
    if bad_terms and talk.terms_asks < MAX_TERMS_ASKS:
        return Move.ASK_TERMS
    if bad_terms:
        # They were asked once and cannot. Repeating a useless offer back only annoys.
        return Move.DECLINE
    if offer.open_questions and not talk.detail_asks and not offer.confirmed:
        # Before any bargain, because "620" and "620 with everything" are different prices.
        return Move.ASK_DETAILS
    if (
        rival_paise is not None
        and rival_paise < offer.price_paise
        and (talk.lowest_rival_told is None or rival_paise < talk.lowest_rival_told)
        # After "that is my last price" a rival wins nothing, and more of them hang up.
        # Unless they ask for it themselves.
        and (talk.wants_rival or not (talk.impatient or offer.final))
    ):
        return Move.MENTION_RIVAL
    if still_bargaining(talk, offer):
        return Move.ASK_LOWER
    if offer.open_questions and talk.detail_asks < MAX_DETAIL_ASKS and not offer.confirmed:
        return Move.ASK_DETAILS
    if offer.has_missing_terms:
        return Move.ASK_MISSING
    if not offer.confirmed:
        return Move.REPEAT_BACK
    in_the_end = max(offer.price_paise, offer.all_in_paise or 0)
    if in_the_end <= limits.max_price_paise and not offer.lacks_need:
        return Move.HOLD
    return Move.DECLINE
