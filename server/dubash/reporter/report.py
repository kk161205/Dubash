"""Tells the user what happened. Code writes every sentence, so no fact can be wrong.

A model wrote this at first. It was told every fact, and still said that 680 is above 700.
"""

import re
import sqlite3
from datetime import date
from typing import Any

from ..clock import spoken_time
from ..desk.follow_ups import next_call
from ..desk.jobs import JOBS
from ..desk.offers import best_offers, load_limits
from ..money import rupees_to_paise, with_commas

WRITTEN_BY_CODE = ("Hindi", "English")
CALL_AGAIN = "I will call them again on my own at"
ABOVE_LIMIT = "gave an offer above the limit"
OUTCOMES = {
    "offer": "gave an offer",
    "no_offer": "gave no offer that works",
    "busy": "was busy",
    "human": "asked to talk to a person",
    "recording_refused": "did not want to be recorded",
    None: "the conversation ended early",
}


def spoken_day(iso: str) -> str:
    day = date.fromisoformat(iso)
    return f"{day.day} {day:%B}"


def closest_offer(db: sqlite3.Connection, task_id: str) -> sqlite3.Row | None:
    """The cheapest confirmed offer that meets the other terms but is above the limit."""
    limits = load_limits(db, task_id)
    return db.execute(
        "SELECT offers.*, contacts.name FROM offers"
        " JOIN conversations ON conversations.id = offers.conversation_id"
        " JOIN contacts ON contacts.id = conversations.contact_id"
        " WHERE conversations.task_id = ? AND conversations.kind = 'quote'"
        " AND offers.valid = 1 AND offers.confirmed = 1 AND offers.quantity >= ?"
        " AND offers.delivery_date <= ? AND offers.price_paise > ?"
        " ORDER BY offers.price_paise LIMIT 1",
        (task_id, limits.quantity, limits.needed_by.isoformat(), limits.max_price_paise),
    ).fetchone()


def gather_facts(db: sqlite3.Connection, task_id: str) -> dict[str, Any]:
    task = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    names = {
        row["id"]: row["name"]
        for row in db.execute(
            "SELECT contacts.id, contacts.name FROM contacts"
            " JOIN conversations ON conversations.contact_id = contacts.id"
            " WHERE conversations.task_id = ?",
            (task_id,),
        )
    }
    good = best_offers(db, task_id)
    closest = None if good else closest_offer(db, task_id)
    suppliers = []
    for row in db.execute(
        "SELECT conversations.*, contacts.name, contacts.best_time FROM conversations"
        " JOIN contacts ON contacts.id = conversations.contact_id"
        # Only the newest talk with each supplier counts.
        " WHERE task_id = ? AND kind = 'quote' AND NOT EXISTS (SELECT 1 FROM conversations AS newer"
        " WHERE newer.task_id = conversations.task_id AND newer.kind = 'quote'"
        " AND newer.contact_id = conversations.contact_id AND newer.rowid > conversations.rowid)"
        " ORDER BY started_at",
        (task_id,),
    ):
        offer = db.execute(
            "SELECT price_paise, delivery_date FROM offers"
            " WHERE conversation_id = ? AND valid = 1 AND confirmed = 1",
            (row["id"],),
        ).fetchone()
        fact = {"name": row["name"], "result": OUTCOMES[row["outcome"]]}
        if offer:
            fact |= {
                "price": f"₹{with_commas(offer['price_paise'])} {JOBS[task['job']].each}",
                "delivery": spoken_day(offer["delivery_date"]),
            }
            if offer["price_paise"] > task["max_price_paise"]:
                # Dubash told this supplier that the user will decide, so say it clearly.
                fact["result"] = ABOVE_LIMIT
        elif heard := db.execute(
            "SELECT price_paise FROM offers WHERE conversation_id = ? AND valid = 1",
            (row["id"],),
        ).fetchone():
            # The screen shows this price too, so "gave no price" would be wrong.
            if heard["price_paise"]:
                fact["unconfirmed"] = f"₹{with_commas(heard['price_paise'])}"
        if not offer and (due := next_call(db, task_id, row["contact_id"])):
            fact[CALL_AGAIN] = spoken_time(due)
        suppliers.append(fact)
    need = JOBS[task["job"]].need(task["quantity"], task["item"])
    facts: dict[str, Any] = {
        "job": task["job"],
        "wanted": f"{need} by {spoken_day(task['needed_by'])}",
        "user's limit": f"₹{with_commas(task['max_price_paise'])} {JOBS[task['job']].each}",
        "suppliers": suppliers,
        "best offer": None,
    }
    if good:
        best = good[0]
        facts["best offer"] = {
            "name": names[best["contact_id"]],
            "price": f"₹{with_commas(best['price_paise'])}",
            "total": f"₹{with_commas(best['price_paise'] * task['quantity'])}",
            "delivery": spoken_day(best["delivery_date"]),
        }
        same = [
            names[row["contact_id"]]
            for row in good[1:]
            if (row["price_paise"], row["delivery_date"])
            == (best["price_paise"], best["delivery_date"])
        ]
        if same:
            facts["equally good"] = same
    if closest:
        above = closest["price_paise"] - task["max_price_paise"]
        facts["closest offer above the limit"] = {
            "name": closest["name"],
            "price": f"₹{with_commas(closest['price_paise'])}",
            "above the limit by": f"₹{with_commas(above)}",
        }
    return facts


HINDI_MONTHS = {
    "January": "जनवरी",
    "February": "फ़रवरी",
    "March": "मार्च",
    "April": "अप्रैल",
    "May": "मई",
    "June": "जून",
    "July": "जुलाई",
    "August": "अगस्त",
    "September": "सितंबर",
    "October": "अक्टूबर",
    "November": "नवंबर",
    "December": "दिसंबर",
}


def in_hindi(when: str) -> str:
    """ "26 December, 6:55 pm" the way it is said in Hindi, because the report is read aloud."""

    def clock(found: re.Match[str]) -> str:
        hour, half = int(found[1]), found[3]
        if half == "am":
            part = "सुबह"
        elif hour == 12 or hour < 4:
            part = "दोपहर"
        else:
            part = "शाम" if hour < 8 else "रात"
        minutes = "" if found[2] == "00" else f":{found[2]}"
        return f"{part} {hour}{minutes} बजे"

    when = re.sub(r"(\d+):(\d\d) (am|pm)", clock, when)
    return re.sub("|".join(HINDI_MONTHS), lambda found: HINDI_MONTHS[found[0]], when)


def _others(facts: dict[str, Any], language: str) -> str:
    """One short sentence for each supplier who did not make the best offer."""
    best = facts["best offer"]
    by, until = ("for a visit on", "को आकर") if facts.get("job") == "repair" else ("by", "तक")
    lines = []
    priced = sum("price" in fact for fact in facts["suppliers"])
    # A list of prices is tiring to hear, and the screen shows them all.
    together = bool(best) and priced > 2
    if together:
        lines.append(
            f"बाकी {priced - 1} दाम इससे बेहतर नहीं हैं।"
            if language == "Hindi"
            else f"The other {priced - 1} offers are not better."
        )
    asked = [fact for fact in facts["suppliers"] if "price" in fact]
    all_above = len(asked) > 1 and all(fact["result"] == ABOVE_LIMIT for fact in asked)
    if all_above:
        # The user has to choose a new limit, and for that only the lowest price matters.
        lowest = min(asked, key=lambda fact: rupees_to_paise(fact["price"].split()[0]) or 0)
        price = lowest["price"].split()[0]
        lines.append(
            f"सबसे कम दाम {price} था, {lowest['name']} से।"
            if language == "Hindi"
            else f"The lowest price was {price}, from {lowest['name']}."
        )
    for fact in facts["suppliers"]:
        name, price, time = fact["name"], fact.get("price"), fact.get(CALL_AGAIN)
        if best and name == best["name"]:
            continue
        if price and (together or all_above):
            continue
        price = price and price.split()[0]
        above = fact["result"] == ABOVE_LIMIT
        if language == "Hindi":
            if price:
                extra = ", जो आपकी सीमा से ज़्यादा है" if above else ""
                lines.append(
                    f"{name} ने {price} का दाम दिया, {in_hindi(fact['delivery'])} {until}{extra}।"
                )
            elif fact["result"] == OUTCOMES["busy"]:
                again = f" मैं {in_hindi(time)} फिर बात करूँगी।" if time else ""
                lines.append(f"{name} के पास समय नहीं था।{again}")
            elif heard := fact.get("unconfirmed"):
                lines.append(f"{name} ने {heard} कहा, पर उसे पक्का नहीं किया।")
            else:
                lines.append(f"{name} से कोई दाम नहीं मिला।")
        elif price:
            extra = ", which is above your limit" if above else ""
            lines.append(f"{name} offered {price} {by} {fact['delivery']}{extra}.")
        elif fact["result"] == OUTCOMES["busy"]:
            again = f" I will call again at {time}." if time else ""
            lines.append(f"{name} was busy.{again}")
        elif heard := fact.get("unconfirmed"):
            lines.append(f"{name} said {heard} but did not confirm it.")
        else:
            lines.append(f"{name} gave no price.")
    return " ".join(lines)


def _first_and_last(facts: dict[str, Any], language: str) -> tuple[str, str]:
    """The parts that the user decides on. Code writes them, so they are always right."""
    best = facts["best offer"]
    if language == "Hindi":
        if not best:
            return "आपकी सीमा के अंदर कोई दाम नहीं मिला।", "आप क्या करना चाहेंगे?"
        if facts.get("job") == "repair":
            return (
                f"सबसे अच्छा दाम {best['name']} का है: पूरे काम के {best['price']}, और"
                f" {in_hindi(best['delivery'])} को आ जाएँगे।",
                "अभी कुछ पक्का नहीं हुआ है। क्या मैं समय पक्का कर दूँ?",
            )
        return (
            f"सबसे अच्छा दाम {best['name']} का है: एक का {best['price']}, कुल {best['total']}, "
            f"{in_hindi(best['delivery'])} तक।",
            "अभी कुछ पक्का नहीं हुआ है। क्या मैं आगे बढ़ूँ?",
        )
    if not best:
        return "No offer was within your limit.", "What would you like to do?"
    if facts.get("job") == "repair":
        return (
            f"The best offer is from {best['name']}: {best['price']} for the whole job,"
            f" with a visit on {best['delivery']}.",
            "Nothing is booked yet. Shall I book it?",
        )
    return (
        f"The best offer is from {best['name']}: {best['price']} each, {best['total']} in all,"
        f" with delivery by {best['delivery']}.",
        "Nothing is agreed yet. Shall I go ahead?",
    )


def write_report(facts: dict[str, Any], language: str) -> str:
    """In short sentences, because it is also read aloud."""
    first, last = _first_and_last(facts, language)
    return " ".join(filter(None, (first, _others(facts, language), last)))
