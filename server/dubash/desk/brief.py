"""The only facts that may leave the server for the calling agent."""

import json
import re
import sqlite3
from dataclasses import asdict, dataclass
from datetime import date

from ..clock import india_today, spoken_date
from ..money import format_rupees, rupees_to_paise
from .jobs import job_for
from .terms import Needs, load_terms

# Dubash speaks for this person if it does not know a name.
NOBODY = "अपने ग्राहक"


class LimitInText(Exception):
    """The user's own words mention their limit, so they must not be shared."""


@dataclass(frozen=True)
class AgentBrief:
    """There is no field for the limit here, on purpose."""

    conversation_id: str
    user_name: str
    supplier_name: str
    start_language: str
    item: str
    quantity: int
    # What Dubash asks for, in the words of this chore.
    need: str
    price_name: str
    day_name: str
    needed_by: str
    today: str
    shareable_facts: str
    last_price_rupees: str

    def as_variables(self) -> dict[str, str | int]:
        return asdict(self)


@dataclass(frozen=True)
class ConfirmBrief:
    """The approved terms, for a confirming conversation."""

    conversation_id: str
    user_name: str
    supplier_name: str
    start_language: str
    item: str
    quantity: int
    need: str
    price_name: str
    day_name: str
    price_rupees: str
    needed_by: str
    today: str

    def as_variables(self) -> dict[str, str | int]:
        return asdict(self)


def build_confirm_brief(db: sqlite3.Connection, conversation_id: str) -> ConfirmBrief:
    row = db.execute(
        "SELECT tasks.user_name, tasks.item, tasks.job, contacts.name, contacts.preferred_language,"
        " offers.price_paise, offers.quantity, offers.delivery_date, offers.conversation_id"
        " FROM conversations JOIN tasks ON tasks.id = conversations.task_id"
        " JOIN contacts ON contacts.id = conversations.contact_id"
        " JOIN approvals ON approvals.id = conversations.approval_id"
        " JOIN offers ON offers.id = approvals.offer_id WHERE conversations.id = ?",
        (conversation_id,),
    ).fetchone()
    job = job_for(row["job"], row["item"])
    return ConfirmBrief(
        conversation_id=conversation_id,
        user_name=row["user_name"],
        supplier_name=row["name"],
        start_language=row["preferred_language"] or "Hindi",
        item=row["item"],
        quantity=row["quantity"],
        # The user said yes to these too, so the supplier hears them again.
        need=", ".join(
            filter(
                None,
                (
                    job.need(row["quantity"], row["item"]),
                    load_terms(db, row["conversation_id"]).in_words(),
                ),
            )
        ),
        price_name=job.price_name,
        day_name=job.day_name,
        price_rupees=format_rupees(row["price_paise"]),
        needed_by=spoken_date(date.fromisoformat(row["delivery_date"])),
        today=f"{india_today():%A} {spoken_date(india_today())} {india_today().year}",
    )


def _second_call(db: sqlite3.Connection, conversation_id: str, task: sqlite3.Row) -> str:
    """What Dubash needs to know when it asks a shop once more about the offer it already gave."""
    offer = db.execute(
        "SELECT offers.price_paise FROM conversations JOIN offers"
        " ON offers.id = conversations.improves_offer WHERE conversations.id = ?",
        (conversation_id,),
    ).fetchone()
    if offer is None:
        return ""
    price = (
        f"{format_rupees(offer['price_paise'])} rupees {job_for(task['job'], task['item']).each}"
    )
    terms = load_terms(db, conversation_id).in_words()
    return (
        f"This is your second call today. You already have their offer: {price}"
        f"{', ' + terms if terms else ''}. Do not ask for the price, the number, the day or the"
        " terms again. If you have not asked yet, say that your customer is choosing now, and ask"
        f" kindly if they can do a little better than {price}. Whatever they answer, call"
        " record_offer with their price. If they say no, that is the old price"
    )


def build_brief(db: sqlite3.Connection, conversation_id: str) -> AgentBrief:
    row = db.execute(
        "SELECT tasks.*, contacts.name, contacts.preferred_language, contacts.last_price_paise"
        " FROM conversations JOIN tasks ON tasks.id = conversations.task_id"
        " JOIN contacts ON contacts.id = conversations.contact_id WHERE conversations.id = ?",
        (conversation_id,),
    ).fetchone()
    shared = json.loads(row["shareable_facts"])
    if needs := Needs(**json.loads(row["needs"])).in_words():
        shared.append(f"It must come with {' and '.join(needs)}")
    improves = _second_call(db, conversation_id, row)
    if (
        not improves
        and db.execute(
            "SELECT 1 FROM conversations AS now JOIN conversations AS before"
            " ON before.task_id = now.task_id AND before.contact_id = now.contact_id"
            " AND before.kind = 'quote' AND before.rowid < now.rowid WHERE now.id = ?",
            (conversation_id,),
        ).fetchone()
    ):
        shared.append(
            "You called them earlier, they had no time, and they asked you to call again. Begin"
            " with that in a few natural words, such as आपने थोड़ी देर बाद फ़ोन करने को कहा था"
        )
    facts = "; ".join(shared)
    for text in (row["item"], facts, row["name"], row["user_name"]):
        numbers = re.findall(r"\d[\d,]*(?:\.\d+)?", text)
        if row["max_price_paise"] in {rupees_to_paise(number) for number in numbers}:
            raise LimitInText("The item or shared facts mention your maximum price. Remove it.")
    if improves:
        # After the check, because their own earlier price may well be the user's highest one.
        facts = "; ".join([*shared, improves])
    last = row["last_price_paise"]
    job = job_for(row["job"], row["item"])
    return AgentBrief(
        conversation_id=conversation_id,
        user_name=row["user_name"],
        supplier_name=row["name"],
        start_language=row["preferred_language"] or "Hindi",
        item=row["item"],
        quantity=row["quantity"],
        need=job.need(row["quantity"], row["item"]),
        price_name=job.price_name,
        day_name=job.day_name,
        needed_by=spoken_date(date.fromisoformat(row["needed_by"])),
        today=f"{india_today():%A} {spoken_date(india_today())} {india_today().year}",
        shareable_facts=facts,
        last_price_rupees=format_rupees(last) if last else "",
    )
