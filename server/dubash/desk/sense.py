"""Whether a highest price makes sense, before any supplier is called.

Nobody sells an iPhone for 10 rupees, and four calls would not change that. The usual price is
only an estimate, so code refuses just the hopeless cases, asks about the doubtful ones, and says
a word about the rest.
"""

from enum import StrEnum


class Sense(StrEnum):
    FINE = "FINE"
    # Nobody is called.
    HOPELESS = "HOPELESS"
    # The user is asked once, and may insist.
    VERY_LOW = "VERY_LOW"
    LOOKS_LIKE_TOTAL = "LOOKS_LIKE_TOTAL"
    # The estimate may be for a pack, so it is not shown.
    UNSURE = "UNSURE"
    # The job starts, with a word about it.
    LOW = "LOW"
    HIGH = "HIGH"


HOPELESS_SHARE = 0.15
# The estimate for a pen can be the price of a pack, so for cheap things Dubash only asks.
SURE_FROM_PAISE = 500_00
PACKS = (10, 12, 20, 24, 30, 50, 100, 500, 1000)
VERY_LOW_SHARE = 0.4
LOW_SHARE = 0.75
HIGH_SHARE = 3


def _near(paise: float, usual_paise: int) -> bool:
    return 0.4 <= paise / usual_paise <= 2.5


def _price_of_a_pack(limit_paise: int, usual_paise: int, quantity: int) -> bool:
    """300 eggs at 8 rupees, and an estimate of 300: that is the price of a tray."""
    return quantity > 1 and any(
        _near(limit_paise * pack, usual_paise) for pack in (*PACKS, quantity)
    )


def judge(
    limit_paise: int,
    usual_paise: int,
    quantity: int,
    cheapest_paise: int | None = None,
    sure: bool = True,
) -> Sense:
    share = limit_paise / usual_paise
    if not sure:
        return Sense.UNSURE if share < VERY_LOW_SHARE else Sense.FINE
    if share < HOPELESS_SHARE:
        if _price_of_a_pack(limit_paise, usual_paise, quantity):
            return Sense.UNSURE
        # The simplest kind may cost far less than the usual one.
        hopeless = cheapest_paise is None or limit_paise < cheapest_paise * VERY_LOW_SHARE
        if hopeless and usual_paise >= SURE_FROM_PAISE:
            return Sense.HOPELESS
    if share < VERY_LOW_SHARE:
        return Sense.VERY_LOW
    if share < LOW_SHARE:
        return Sense.LOW
    if share < HIGH_SHARE:
        return Sense.FINE
    if quantity > 1 and _near(limit_paise / quantity, usual_paise):
        return Sense.LOOKS_LIKE_TOTAL
    return Sense.HIGH


def meant_thousands(limit_paise: int, usual_paise: int) -> int | None:
    """ "70" for a phone may mean 70 thousand."""
    meant = limit_paise * 1000
    return meant if _near(meant, usual_paise) else None


def roughly(paise: int) -> int:
    """An estimate must not look exact: 1,28,450 becomes 1,30,000."""
    step = 10 ** max(2, len(str(paise)) - 2)
    return round(paise / step) * step
