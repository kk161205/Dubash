"""The chores Dubash can do on the phone, and the words that differ between them.

The rules are the same for all of them. A repair is one job, so its quantity is always 1,
its price is for the whole job, and its date is the day of the visit.
"""

import sqlite3
from dataclasses import dataclass
from typing import Literal

Kind = Literal["buy", "repair"]


def count_of(quantity: int, item: str) -> str:
    """ "1 750 W mixer" was once read as a mixer of 1750 W."""
    if not item[:1].isdigit():
        return f"{quantity} {item}"
    return f"one {item}" if quantity == 1 else f"{quantity} pieces of {item}"


@dataclass(frozen=True)
class Job:
    price_name: str
    day_name: str
    # After an amount, such as "680 rupees for each piece".
    each: str
    ask_day: str
    can_do: str
    repeat: str
    last_price_in_hindi: str
    rival_in_hindi: str

    def need(self, quantity: int, item: str) -> str:
        return count_of(quantity, item) if self is BUY else item


BUY = Job(
    price_name="the price for one piece",
    day_name="the delivery date",
    each="for each piece",
    ask_day="what the exact delivery date is",
    can_do="can supply {quantity} pieces by {day} or on any day before that",
    repeat="{price} rupees for each piece, for an order of {wanted}, by {day}",
    last_price_in_hindi="इस ऑर्डर के लिए आपका आख़िरी भाव क्या होगा?",
    rival_in_hindi="जी, मेरे पास {price} रुपये का एक और ऑफ़र है। क्या आप इससे बेहतर कर पाएँगे?",
)
REPAIR = Job(
    price_name="the price for the whole job, with the visit and parts",
    day_name="the day they can come",
    each="for the whole job",
    ask_day="which day they can come",
    can_do="can come by {day} or on any day before that",
    repeat="{price} rupees for the whole job, with the visit and parts, coming on {day}",
    last_price_in_hindi="इस काम के लिए आपका आख़िरी भाव क्या होगा?",
    rival_in_hindi="जी, मेरे पास {price} रुपये का एक और ऑफ़र है। क्या आप इससे बेहतर कर पाएँगे?",
)
JOBS: dict[str, Job] = {"buy": BUY, "repair": REPAIR}


@dataclass(frozen=True)
class Reason:
    """A true reason for a lower price. Each one is used once in a talk."""

    english: str
    hindi: str


# What the user can offer in return. It is said as a condition, because nothing is agreed yet.
OFFERS = {
    "pays_now": Reason(
        "if the payment comes at once",
        "जी, अगर पैसे तुरंत मिल जाएँ, तो",
    ),
    "pick_up": Reason(
        "if the buyer picks it up themselves",
        "जी, अगर सामान वे ख़ुद उठा लें, तो",
    ),
    "repeat": Reason(
        "as the buyer needs this regularly",
        "जी, उन्हें यह सामान बार-बार चाहिए होता है, तो",
    ),
}


def true_reasons(job: Job, quantity: int, can_offer: list[str]) -> list[Reason]:
    """The strongest first. Dubash does not know if a price is high, so it never says so."""
    reasons = [OFFERS[one] for one in OFFERS if one in can_offer]
    if job is REPAIR:
        everything = "for everything together, with the visit and parts"
        return [*reasons, Reason(everything, "जी, आने का और सामान का सब मिलाकर")]
    if quantity > 1:
        reasons.append(
            Reason(
                f"as all {quantity} are one single order", f"जी, पूरे {quantity} एक ही ऑर्डर में हैं, तो"
            )
        )
    return reasons


def together(reasons: list[Reason]) -> Reason:
    if len(reasons) == 1:
        return reasons[0]
    parts = [one.hindi.removeprefix("जी, ").removesuffix(", तो") for one in reasons]
    return Reason(" and ".join(one.english for one in reasons), f"जी, {', और '.join(parts)}, तो")


def job_of(db: sqlite3.Connection, task_id: str) -> Job:
    return JOBS[db.execute("SELECT job FROM tasks WHERE id = ?", (task_id,)).fetchone()["job"]]
