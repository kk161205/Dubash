"""U1 and U2: the order of the rules, and that nothing above the limit is held."""

import random
from datetime import date, timedelta

import pytest

from dubash.desk.rules import Limits, Move, Offer, Talk, counter_price, next_move

FRIDAY = date(2027, 1, 1)
LIMITS = Limits(quantity=50, needed_by=FRIDAY, max_price_paise=70000)


def offer(price=68000, quantity=50, day=FRIDAY, confirmed=True, final=False):
    return Offer(price, quantity, day, confirmed, final)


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
        (offer(confirmed=False), Talk(price_asks=2), None, Move.ASK_LOWER),
        (offer(confirmed=False), Talk(price_asks=3), None, Move.REPEAT_BACK),
        (offer(confirmed=False), Talk(price_asks=2, asks_at_this_price=2), None, Move.REPEAT_BACK),
        (offer(confirmed=False), Talk(price_asks=1, asked_at=(75000,)), None, Move.ASK_LOWER),
        (
            offer(confirmed=False),
            Talk(price_asks=2, asked_at=(75000, 68000)),
            None,
            Move.REPEAT_BACK,
        ),
        (offer(confirmed=False, final=True), Talk(), None, Move.REPEAT_BACK),
        (offer(quantity=49), Talk(), None, Move.ASK_TERMS),
        (offer(day=FRIDAY + timedelta(1)), Talk(), None, Move.ASK_TERMS),
        (offer(quantity=49), Talk(terms_asks=1), None, Move.DECLINE),
        (offer(), Talk(), 65000, Move.MENTION_RIVAL),
        (offer(final=True), Talk(price_asks=2), 65000, Move.MENTION_RIVAL),
        (offer(), Talk(lowest_rival_told=65000), 65000, Move.HOLD),
        (offer(), Talk(lowest_rival_told=65000), 64999, Move.MENTION_RIVAL),
        # A confirmed price is never bargained again.
        (offer(), Talk(), 68000, Move.HOLD),
        (offer(final=True), Talk(), None, Move.HOLD),
        (offer(price=70000, final=True), Talk(), None, Move.HOLD),
        (offer(price=70001, final=True), Talk(), None, Move.DECLINE),
        (offer(price=70001), Talk(price_asks=2), None, Move.DECLINE),
    ],
)
def test_each_rule(heard, talk, rival, expected):
    assert next_move(LIMITS, talk, heard, rival) is expected


@pytest.mark.parametrize(
    ("price", "asked_at", "counter"),
    [
        (72000, (), 65000),
        (70000, (72000,), 67000),
        # They agreed to the 650 that Dubash named, so only their last price is asked for.
        (65000, (72000,), None),
        (69000, (72000, 70000), None),
        (1500, (), 1400),
        (100, (), None),
    ],
)
def test_counter_comes_from_the_suppliers_price_alone(price, asked_at, counter):
    assert counter_price(price, asked_at) == counter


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
        talk = Talk(rng.randint(0, 1), rng.randint(0, 2), rng.choice([None, rng.randint(1, 1200)]))
        rival = rng.choice([None, rng.randint(1, 1200)])
        if next_move(limits, talk, heard, rival) is Move.HOLD:
            held += 1
            assert heard.confirmed
            assert heard.price_paise <= limits.max_price_paise
            assert heard.quantity >= limits.quantity
            assert heard.delivery_date <= limits.needed_by
    assert held > 500


def test_after_a_refusal_only_the_last_price_is_asked_for():
    assert counter_price(72000, (72000,)) is None


def test_no_counter_is_as_high_as_a_price_they_gave():
    # First 480, then "it is 550 now". 520 would be more than they wanted before.
    assert counter_price(55000, (48000,)) is None
