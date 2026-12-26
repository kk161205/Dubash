"""The chores Dubash can do on the phone, and the words that differ between them.

The rules are the same for all of them. A repair is one job, so its quantity is always 1,
its price is for the whole job, and its date is the day of the visit.
"""

import sqlite3
from dataclasses import dataclass
from typing import Literal

Kind = Literal["buy", "repair"]


@dataclass(frozen=True)
class Job:
    price_name: str
    day_name: str
    # After an amount, such as "680 rupees for each piece".
    each: str
    ask_day: str
    can_do: str
    repeat: str
    first_reason: str
    second_reason: str
    asks_in_hindi: tuple[str, str]
    last_price_in_hindi: str
    rival_in_hindi: str

    def need(self, quantity: int, item: str) -> str:
        return f"{quantity} {item}" if self is BUY else item


BUY = Job(
    price_name="the price for one piece",
    day_name="the delivery date",
    each="for each piece",
    ask_day="what the exact delivery date is",
    can_do="can supply {quantity} pieces by {day} or on any day before that",
    repeat="{price} rupees for each piece, for an order of {quantity} {item}, by {day}",
    first_reason="this is a bit high for an order of {quantity} {item}",
    second_reason="all {quantity} {item} are one single order",
    asks_in_hindi=(
        "जी, इतने बड़े ऑर्डर के लिए यह थोड़ा ज़्यादा है। एक का {price} रुपये हो पाएगा?",
        "समझता हूँ जी, पर पूरा ऑर्डर एक साथ है। क्या {price} रुपये तक आ सकते हैं?",
    ),
    last_price_in_hindi="अच्छा, तो इस ऑर्डर के लिए आपका आख़िरी भाव क्या होगा?",
    rival_in_hindi="जी, मेरे पास {price} रुपये का एक और ऑफ़र है। क्या आप इससे बेहतर कर पाएँगे?",
)
REPAIR = Job(
    price_name="the price for the whole job, with the visit and parts",
    day_name="the day they can come",
    each="for the whole job",
    ask_day="which day they can come",
    can_do="can come by {day} or on any day before that",
    repeat="{price} rupees for the whole job, with the visit and parts, coming on {day}",
    first_reason="this is a bit high for this job",
    second_reason="you would like one price for everything, with the visit and parts",
    asks_in_hindi=(
        "जी, इस काम के लिए यह थोड़ा ज़्यादा है। {price} रुपये में हो पाएगा?",
        "समझता हूँ जी। आने का और सामान का सब मिलाकर {price} रुपये में कर पाएँगे?",
    ),
    last_price_in_hindi="अच्छा, तो इस काम के लिए आपका आख़िरी भाव क्या होगा?",
    rival_in_hindi="जी, मेरे पास {price} रुपये का एक और ऑफ़र है। क्या आप इससे बेहतर कर पाएँगे?",
)
JOBS: dict[str, Job] = {"buy": BUY, "repair": REPAIR}


def job_of(db: sqlite3.Connection, task_id: str) -> Job:
    return JOBS[db.execute("SELECT job FROM tasks WHERE id = ?", (task_id,)).fetchone()["job"]]
