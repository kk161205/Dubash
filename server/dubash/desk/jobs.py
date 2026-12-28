"""The chores Dubash can do on the phone, and the words that differ between them.

The rules are the same for all of them. A repair is one job, so its quantity is always 1,
its price is for the whole job, and its date is the day of the visit.
"""

import re
import sqlite3
from dataclasses import dataclass, replace
from typing import Literal

from .units import Unit, thing_of, unit_of

Kind = Literal["buy", "repair"]


A_LOT = re.compile(r"\d[\d.]* (?:kg|gram|किलो|ग्राम) ")


def count_of(quantity: int, item: str) -> str:
    """ "1 750 W mixer" was once read as a mixer of 1750 W."""
    if quantity == 1 and (unit := unit_of(item)):
        return f"1 {unit.one} of {thing_of(item)}"
    if not item[:1].isdigit():
        return f"{quantity} {item}"
    if quantity == 1 and A_LOT.match(item):
        return item  # "2.5 kg tomatoes" are not one thing.
    if re.search(r"[\u0900-\u0963]", item):
        return f"एक {item}" if quantity == 1 else f"{quantity} पीस {item}"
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
    # Of a thing that is not sold by the piece.
    unit: Unit | None = None

    @property
    def buys(self) -> bool:
        return self.price_name != REPAIR.price_name

    def count(self, quantity: int) -> tuple[str, str]:
        """How many, for the shop: "50 pieces" or "10 kg", in English and Hindi."""
        if not self.unit:
            return f"{quantity} pieces", f"{quantity} पीस"
        return (
            f"{quantity} {self.unit.one if quantity == 1 else self.unit.many}",
            f"{quantity} {self.unit.hindi}",
        )

    def need(self, quantity: int, item: str) -> str:
        return count_of(quantity, item) if self.buys else item


BUY = Job(
    price_name="the price for one piece",
    day_name="the delivery date",
    each="for each piece",
    ask_day="what the exact delivery date is",
    can_do="can supply {quantity} by {day} or on any day before that",
    repeat="{price} rupees for each piece, for an order of {wanted}, by {day}",
    last_price_in_hindi="इस ऑर्डर के लिए आपका आख़िरी भाव क्या होगा?",
    rival_in_hindi="जी, मेरे पास {price} रुपये का एक और ऑफ़र है{terms}। क्या आप इससे बेहतर कर पाएँगे?",
)
REPAIR = Job(
    price_name="the price for the whole job, with the visit and parts",
    day_name="the day they can come",
    each="for the whole job",
    ask_day="which day they can come",
    can_do="can come by {day} or on any day before that",
    repeat="{price} rupees for the whole job, with the visit and parts, coming on {day}",
    last_price_in_hindi="इस काम के लिए आपका आख़िरी भाव क्या होगा?",
    rival_in_hindi="जी, मेरे पास {price} रुपये का एक और ऑफ़र है{terms}। क्या आप इससे बेहतर कर पाएँगे?",
)
JOBS: dict[str, Job] = {"buy": BUY, "repair": REPAIR}


def job_for(kind: str, item: str) -> Job:
    """The words for this thing: a price for each kilo of rice, and for each chair."""
    unit = unit_of(item) if kind == "buy" else None
    if not unit:
        return JOBS[kind]
    return replace(
        BUY,
        price_name=f"the price for one {unit.one}",
        each=f"for each {unit.one}",
        repeat=BUY.repeat.replace("each piece", f"each {unit.one}"),
        unit=unit,
    )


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
    if not job.buys:
        everything = "for everything together, with the visit and parts"
        return [*reasons, Reason(everything, "जी, आने का और सामान का सब मिलाकर")]
    if quantity > 1:
        count, hindi = job.count(quantity) if job.unit else (quantity, quantity)
        reasons.append(
            Reason(f"as all {count} are one single order", f"जी, पूरे {hindi} एक ही ऑर्डर में हैं, तो")
        )
    return reasons


def together(reasons: list[Reason]) -> Reason:
    if len(reasons) == 1:
        return reasons[0]
    parts = [one.hindi.removeprefix("जी, ").removesuffix(", तो") for one in reasons]
    return Reason(" and ".join(one.english for one in reasons), f"जी, {', और '.join(parts)}, तो")


def job_of(db: sqlite3.Connection, task_id: str) -> Job:
    task = db.execute("SELECT job, item FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return job_for(task["job"], task["item"])
