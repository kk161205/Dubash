"""What follows the yes: the order in clear lines, and an enquiry for each real shop.

Dubash sends nothing. The user copies the enquiry, or opens WhatsApp with it and sends it. It
never holds the user's highest price, and never an AI supplier's price.
"""

import json
import re
import sqlite3
from datetime import date
from typing import Any
from urllib.parse import quote

from .clock import spoken_date
from .desk.brief import NOBODY
from .desk.jobs import count_of, job_of
from .desk.offers import best_offers
from .desk.terms import Needs, Terms, load_needs, load_terms
from .desk.units import unit_of
from .money import with_commas

# "079 71..." and "080 4..." are landlines or forwarded directory numbers, without WhatsApp.
LANDLINE = re.compile(r"^\+91(?:[1-5]|79[47]1|794|804)")
DIRECTORIES = ("indiamart", "justdial", "tradeindia", "sulekha", "exportersindia")


def through(source: str, phone: str) -> str | None:
    """The directory that forwards this number, so that nobody takes it for the shop's own."""
    for name in DIRECTORIES:
        if name in source.lower():
            return {"indiamart": "IndiaMART", "justdial": "Justdial"}.get(name, name.title())
    # IndiaMART gives shops such numbers, which they also print on their own pages.
    return "a forwarding service" if re.match(r"^\+91(?:7971|794|804)", phone) else None


def asked_for(needs: Needs, language: str) -> list[str]:
    """What the user insists on, as short questions."""
    hindi = language == "Hindi"
    lines = [("Is the price with GST and delivery?", "क्या दाम में जीएसटी और डिलीवरी शामिल है?")[hindi]]
    if needs.bill:
        lines.append(("I need a GST bill.", "मुझे जीएसटी बिल चाहिए।")[hindi])
    if needs.warranty_months:
        months = needs.warranty_months
        length = ("", "") if months == 1 else (f" of {months} months", f"{months} महीने की ")
        lines.append((f"I need a warranty{length[0]}.", f"मुझे {length[1]}वारंटी चाहिए।")[hindi])
    if needs.brand:
        lines.append((f"It must be {needs.brand}.", f"{needs.brand} ही चाहिए।")[hindi])
    return lines


def _so_many(count: int, item: str) -> str:
    return count_of(count, item) if unit_of(item) else f"{count} x {item}"


def enquiry(db: sqlite3.Connection, task_id: str) -> str:
    """The message for a real shop. In English, which every shop can read."""
    task = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    job, needs = job_of(db, task_id), load_needs(db, task_id)
    place = db.execute("SELECT value FROM profile WHERE name = 'place'").fetchone()
    day = spoken_date(date.fromisoformat(task["needed_by"]))
    where = f" in {place['value']}" if place else ""
    if job.buys:
        best = f"your best price for one{f' {job.unit.one}' if job.unit else ''}"
        first = f"I need {_so_many(task['quantity'], task['item'])}{where}, by {day}."
        ask = f"What is {best}, and can you deliver by then?"
    else:
        first = f"I need {task['item']}{where}, by {day}."
        ask = "What would the whole job cost, and which day can you come?"
    facts = [fact.rstrip(".") + "." for fact in json.loads(task["shareable_facts"])]
    lines = ["Hello,", first, *facts, ask]
    lines += asked_for(needs, "English") if job.buys else asked_for(needs, "English")[1:]
    name = task["user_name"]
    lines.append("Thank you" + ("." if name == NOBODY else f", {name}."))
    lines.append("(I wrote this with Dubash, an AI assistant.)")
    return "\n".join(lines)


def whatsapp(phone: str, text: str) -> str | None:
    """Opens WhatsApp with the text filled in. The user presses send."""
    if LANDLINE.match(phone):
        return None
    return f"https://wa.me/{phone.removeprefix('+')}?text={quote(text)}"


def _terms(terms: Terms, language: str) -> list[dict[str, str]]:
    hindi = language == "Hindi"
    lines = []

    def add(english: str, in_hindi: str, value: str | None) -> None:
        if value:
            lines.append({"name": in_hindi if hindi else english, "value": value})

    gst = {"included": ("in the price", "दाम में शामिल"), "extra": ("extra", "अलग से")}
    add("GST", "जीएसटी", gst[terms.gst][hindi] if terms.gst else None)
    delivery = {**gst, "none": ("not offered", "नहीं")}
    add("Delivery", "डिलीवरी", delivery[terms.delivery][hindi] if terms.delivery else None)
    if terms.bill is not None:
        add("GST bill", "जीएसटी बिल", (("no", "नहीं"), ("yes", "हाँ"))[terms.bill][hindi])
    if terms.warranty_months is not None:
        months = terms.warranty_months
        some = (f"{months} months", f"{months} महीने")[hindi]
        add("Warranty", "वारंटी", some if months else ("none", "नहीं")[hindi])
    add("Brand", "ब्रांड", terms.brand)
    return lines


def order_of(db: sqlite3.Connection, task_id: str) -> dict[str, Any] | None:
    """The confirmed order, as lines and as one text. Only what the supplier said is in it."""
    task = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    offers = best_offers(db, task_id) if task else []
    if not offers or task["state"] not in ("Agreed", "AwaitingDealApproval"):
        return None
    approved = db.execute(
        "SELECT approvals.offer_id FROM approvals JOIN offers ON offers.id = approvals.offer_id"
        " JOIN conversations ON conversations.id = offers.conversation_id"
        " WHERE conversations.task_id = ? ORDER BY approvals.rowid DESC LIMIT 1",
        (task_id,),
    ).fetchone()
    offer = next((one for one in offers if approved and one["id"] == approved["offer_id"]), None)
    offer = offer or offers[0]
    supplier = db.execute(
        "SELECT name FROM contacts WHERE id = ?", (offer["contact_id"],)
    ).fetchone()["name"]
    language, repair = task["user_language"], not job_of(db, task_id).buys
    unit = unit_of(task["item"])
    price_name = (
        (f"Price for one {unit.one}", f"एक {unit.hindi} का दाम")
        if unit
        else ("Price for one", "एक का दाम")
    )
    hindi, count = language == "Hindi", task["quantity"]
    if not hindi:
        language = "English"
    day = spoken_date(date.fromisoformat(offer["delivery_date"]))
    price, end = with_commas(offer["price_paise"]), with_commas(offer["all_in_paise"])
    lines = [
        {
            "name": ("Supplier", "सप्लायर")[hindi],
            "value": f"{supplier} ({('AI, for practice', 'AI, अभ्यास के लिए')[hindi]})",
        },
        {
            "name": (("What", "क्या"), ("Work", "काम"))[repair][hindi],
            "value": task["item"] if repair else _so_many(count, task["item"]),
        },
        {
            "name": (price_name, ("Price", "दाम"))[repair][hindi],
            "value": f"₹{price}",
        },
        *_terms(load_terms(db, offer["conversation_id"]), language),
        {
            "name": ("Total with everything", "सब मिलाकर कुल")[hindi],
            "value": f"₹{with_commas(offer['all_in_paise'] * count)}"
            + (f" (₹{end} x {count})" if count > 1 else ""),
        },
        {
            "name": (("Delivery by", "डिलीवरी कब तक"), ("Visit on", "कब आएँगे"))[repair][hindi],
            "value": day,
        },
    ]
    title = (("Order", "ऑर्डर"), ("Booking", "बुकिंग"))[repair][hindi]
    text = "\n".join([title, *(f"{one['name']}: {one['value']}" for one in lines)])
    agreed = task["state"] == "Agreed"
    return {"title": title, "practice": True, "agreed": agreed, "lines": lines, "text": text}
