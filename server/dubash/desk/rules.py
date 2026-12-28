"""Chooses Dubash's next move. The first rule that applies wins.

A bargain comes first: Dubash asks for less from the first price on, and only the last
price is repeated back and confirmed.
"""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from .terms import Needs

# So many reasons go with the first request, and the others with the last one.
REASONS_AT_FIRST = 2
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
    # Whether GST and delivery come on top is still open. That changes the price itself.
    cost_is_open: bool = False
    # The smallest order that they take, if the user wants fewer.
    least: int = 0
    # They were asked to sell fewer, and spoke of something else.
    least_is_open: bool = False

    @property
    def has_missing_terms(self) -> bool:
        return self.price_paise is None or self.quantity is None or self.delivery_date is None


@dataclass(frozen=True)
class Talk:
    """What Dubash has already asked in this conversation."""

    terms_asks: int = 0
    lowest_rival_told: int | None = None
    # Each ASK_LOWER and MENTION_RIVAL so far, oldest first.
    pushes: tuple[str, ...] = ()
    # How often Dubash has asked about GST, delivery and the needs.
    detail_asks: int = 0
    # They are in a hurry or annoyed, and how often Dubash asked for less since it heard that.
    impatient: bool = False
    asks_since_impatient: int = 0
    # "If you have a better price, tell me."
    wants_rival: bool = False


def asks_for_last_price(pushes: tuple[str, ...], impatient: bool) -> bool:
    """The first push is open and leaves the number to them, because a named price is often all
    that they give, or an insult. The next question is already the one for their last price."""
    return bool(pushes) or impatient


def last_price_was_asked(talk: Talk) -> bool:
    return Move.ASK_LOWER in talk.pushes[1:] or (talk.impatient and talk.asks_since_impatient > 0)


def still_bargaining(talk: Talk, offer: Offer) -> bool:
    """Few requests win as much as many, and far fewer suppliers hang up."""
    return not (offer.final or offer.confirmed or last_price_was_asked(talk))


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
    if bad_terms and talk.terms_asks < MAX_TERMS_ASKS + offer.least_is_open:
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
        # One rival is told, and none after "that is my last price". More wins nothing, and more
        # of them hang up. Unless they ask for it themselves.
        and (
            talk.wants_rival
            or not (
                talk.impatient
                or offer.final
                or talk.lowest_rival_told is not None
                or last_price_was_asked(talk)
            )
        )
    ):
        return Move.MENTION_RIVAL
    if still_bargaining(talk, offer):
        return Move.ASK_LOWER
    detail_asks = MAX_DETAIL_ASKS + offer.cost_is_open
    if offer.open_questions and talk.detail_asks < detail_asks and not offer.confirmed:
        return Move.ASK_DETAILS
    if offer.has_missing_terms:
        return Move.ASK_MISSING
    if not offer.confirmed:
        return Move.REPEAT_BACK
    in_the_end = max(offer.price_paise, offer.all_in_paise or 0)
    if in_the_end <= limits.max_price_paise and not offer.lacks_need:
        return Move.HOLD
    return Move.DECLINE
