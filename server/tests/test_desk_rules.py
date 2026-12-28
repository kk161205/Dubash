"""U1 and U2: the order of the rules, and that nothing above the limit is held."""

import random
from datetime import date, timedelta

import pytest

from dubash.desk.rules import Limits, Move, Offer, Talk, next_move

LOWER, RIVAL = Move.ASK_LOWER, Move.MENTION_RIVAL
FRIDAY = date(2027, 1, 1)
LIMITS = Limits(quantity=50, needed_by=FRIDAY, max_price_paise=70000)


def offer(price=68000, quantity=50, day=FRIDAY, confirmed=True, final=False):
    return Offer(price, quantity, day, confirmed, final)


def told(rival, *pushes):
    return Talk(lowest_rival_told=rival, pushes=pushes)


@pytest.mark.parametrize(
    ("heard", "talk", "rival", "expected"),
    [
        (offer(price=None), Talk(), None, Move.ASK_MISSING),
        # The bargain starts with the first price, before the other details.
        (offer(quantity=None, day=None, confirmed=False), Talk(), None, Move.ASK_LOWER),
        (offer(quantity=None, final=True), Talk(), None, Move.ASK_MISSING),
        (offer(day=None, final=True), Talk(), None, Move.ASK_MISSING),
        (offer(confirmed=False), Talk(), 60000, Move.MENTION_RIVAL),
        (offer(confirmed=False), Talk(), None, Move.ASK_LOWER),
        # One open request or one rival, then the question for the last price, and that is all.
        (offer(confirmed=False), Talk(pushes=(LOWER,)), None, Move.ASK_LOWER),
        (offer(confirmed=False), Talk(pushes=(LOWER, LOWER)), None, Move.REPEAT_BACK),
        (offer(confirmed=False), Talk(pushes=(LOWER,)), 65000, Move.MENTION_RIVAL),
        (
            offer(confirmed=False),
            told(65000, RIVAL),
            None,
            Move.ASK_LOWER,
        ),
        (
            offer(confirmed=False),
            told(65000, LOWER, RIVAL),
            64000,
            Move.ASK_LOWER,
        ),
        (
            offer(confirmed=False),
            told(65000, RIVAL, LOWER),
            64000,
            Move.REPEAT_BACK,
        ),
        (offer(confirmed=False), Talk(pushes=(LOWER, LOWER)), 65000, Move.REPEAT_BACK),
        (
            offer(confirmed=False),
            Talk(pushes=(LOWER, LOWER), wants_rival=True),
            65000,
            Move.MENTION_RIVAL,
        ),
        (offer(confirmed=False, final=True), Talk(), None, Move.REPEAT_BACK),
        (offer(quantity=49), Talk(), None, Move.ASK_TERMS),
        (offer(day=FRIDAY + timedelta(1)), Talk(), None, Move.ASK_TERMS),
        (offer(quantity=49), Talk(terms_asks=1), None, Move.DECLINE),
        (offer(), Talk(), 65000, Move.MENTION_RIVAL),
        (offer(final=True), Talk(pushes=(LOWER,)), 65000, Move.HOLD),
        (offer(), Talk(lowest_rival_told=65000), 65000, Move.HOLD),
        (offer(), Talk(lowest_rival_told=65000), 64999, Move.HOLD),
        # A confirmed price is never bargained again.
        (offer(), Talk(), 68000, Move.HOLD),
        (offer(final=True), Talk(), None, Move.HOLD),
        (offer(price=70000, final=True), Talk(), None, Move.HOLD),
        (offer(price=70001, final=True), Talk(), None, Move.DECLINE),
        (offer(price=70001), Talk(pushes=(LOWER, LOWER)), None, Move.DECLINE),
    ],
)
def test_each_rule(heard, talk, rival, expected):
    assert next_move(LIMITS, talk, heard, rival) is expected


def test_never_holds_above_the_limit_or_without_the_terms():
    rng = random.Random(7)
    held = 0
    for _ in range(20_000):
        limits = Limits(rng.randint(1, 100), FRIDAY, rng.randint(1, 1000))
        heard = Offer(
            rng.choice([None, rng.randint(1, 1200)]),
            rng.randint(1, 120),
            FRIDAY + timedelta(rng.randint(-3, 3)),
            rng.random() < 0.8,
            rng.random() < 0.5,
        )
        talk = Talk(rng.randint(0, 1), rng.choice([None, rng.randint(1, 1200)]))
        rival = rng.choice([None, rng.randint(1, 1200)])
        if next_move(limits, talk, heard, rival) is Move.HOLD:
            held += 1
            assert heard.confirmed
            assert heard.price_paise <= limits.max_price_paise
            assert heard.quantity >= limits.quantity
            assert heard.delivery_date <= limits.needed_by
    assert held > 500
