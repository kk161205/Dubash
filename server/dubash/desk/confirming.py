"""Reads the approved order out to the shop, and checks that the shop said yes to it.

From a real run: the shop said "yes, two minutes, what do you need?", and the model took that as
the yes to an order that it had never read out. So code writes the sentence and judges the answer.
"""

import sqlite3
from dataclasses import dataclass, fields
from datetime import date
from typing import Any

from ..clock import india_today
from ..planner.days import day_named, day_said
from . import lines
from .brief import NOBODY
from .jobs import Job, count_of, job_of
from .offers import _said_yes, order_in_words, prices_given
from .prices import numbers_said
from .terms import Terms, load_terms, only_what_was_said


@dataclass(frozen=True)
class Approved:
    price_paise: int
    quantity: int
    day: date
    item: str
    user_name: str
    terms: Terms
    job: Job

    @property
    def numbers(self) -> tuple[int, int, date]:
        return self.price_paise, self.quantity, self.day


def load_approved(db: sqlite3.Connection, conversation: sqlite3.Row) -> Approved:
    row = db.execute(
        "SELECT offers.price_paise, offers.quantity, offers.delivery_date, offers.conversation_id,"
        " tasks.item, tasks.user_name, tasks.id AS task_id"
        " FROM approvals JOIN offers ON offers.id = approvals.offer_id"
        " JOIN tasks ON tasks.id = approvals.task_id WHERE approvals.id = ?",
        (conversation["approval_id"],),
    ).fetchone()
    return Approved(
        row["price_paise"],
        row["quantity"],
        date.fromisoformat(row["delivery_date"]),
        row["item"],
        row["user_name"],
        load_terms(db, row["conversation_id"]),
        job_of(db, row["task_id"]),
    )


def read_out(order: Approved) -> dict[str, str]:
    """The whole order as one sentence that ends with a question."""
    known = order.user_name != NOBODY
    english, hindi = lines.repeat(
        order_in_words(
            order.price_paise, order.quantity, order.day, order.item, order.terms, order.job
        ),
        order.price_paise,
        order.quantity,
        order.day,
        order.terms,
        order.job,
    )
    wanted = count_of(order.quantity, order.item) if order.job.buys else order.item
    buyer = f"{order.user_name} जी" if known else "मेरे ग्राहक"
    return {
        "English": f"{order.user_name if known else 'My customer'} has approved your offer for"
        f" {wanted}. {english}",
        "Hindi": f"{buyer} ने {wanted} के लिए आपका ऑफ़र मंज़ूर किया है। {hindi.removeprefix('जी, ')}",
    }


def says_whole_order(words: str, order: Approved) -> bool:
    """Whether these words name the price, the number of pieces and the day."""
    numbers = numbers_said(words)
    one_job = order.quantity == 1 or not order.job.buys
    return (
        order.price_paise / 100 in numbers
        and (one_job or order.quantity in numbers)
        and day_named(words, india_today()) == order.day
    )


def answer_to_read_out(turns: list[tuple[str, str]], order: Approved) -> str | None:
    """What the shop said right after the order was read out, or None if it was not read out."""
    for index in range(len(turns) - 1, -1, -1):
        speaker, words = turns[index]
        if speaker == "dubash" and says_whole_order(words, order):
            answers = [text for who, text in turns[index + 1 :] if who == "supplier"]
            return answers[-1] if answers else None
    return None


def names_another_price(words: str, order: Approved) -> bool:
    theirs = prices_given(words) - {None}
    whole = order.price_paise * order.quantity
    return bool(theirs) and not theirs & {order.price_paise, whole}


def adds_a_cost(words: str, order: Approved) -> bool:
    """ "GST is extra now", which the approved offer did not have."""
    said = only_what_was_said(Terms(), words, set())
    return any(
        getattr(said, name) == "extra" != getattr(order.terms, name) for name in ("gst", "delivery")
    )


def agrees_to_all(words: str, order: Approved) -> bool:
    """A plain yes, in which every number, day and condition is one of the approved ones."""
    if not _said_yes(words.replace("’", "'")):
        return False
    price = order.price_paise / 100
    known = {
        price,
        price * order.quantity,
        order.quantity,
        order.day.day,
        order.day.year,
        order.terms.gst_percent,
        order.terms.delivery_percent,
        order.terms.warranty_months,
        (order.terms.delivery_paise or 0) / 100,
    }
    if order.terms.warranty_months and not order.terms.warranty_months % 12:
        known.add(order.terms.warranty_months // 12)
    if numbers_said(words) - known:
        return False
    if day_said(words, india_today(), order.day) != order.day:
        return False
    said = only_what_was_said(Terms(), words, set())
    return not any(
        _is_new(getattr(said, field.name), getattr(order.terms, field.name))
        for field in fields(Terms)
    )


def _is_new(said: Any, approved: Any) -> bool:
    """A condition that the user has not seen. "GST is included" does not hurt anyone."""
    if said is None or said == approved:
        return False
    return approved is not None or said in ("extra", "none", False)
