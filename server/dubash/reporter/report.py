"""Tells the user what happened. Code writes every sentence, so no fact can be wrong.

A model wrote this at first. It was told every fact, and still said that 680 is above 700.
"""

import re
import sqlite3
from datetime import date
from typing import Any

from ..clock import spoken_time
from ..desk.follow_ups import next_call
from ..desk.jobs import job_for
from ..desk.offers import best_offers, confirmed_offers, talks_that_count
from ..desk.terms import (
    DRAWBACKS,
    HAS_DRAWBACK,
    PROBLEMS,
    Terms,
    cost_in_words,
    load_needs,
    load_terms,
)
from ..desk.units import all_of, per_one
from ..money import with_commas

WRITTEN_BY_CODE = ("Hindi", "English")
CALL_AGAIN = "I will call them again on my own at"
ABOVE_LIMIT = "gave an offer above the limit"
LACKS_NEED = "does not meet every need"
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


def closest_offer(db: sqlite3.Connection, task_id: str) -> dict[str, Any] | None:
    """The cheapest confirmed offer in time, when none meets the limit and every need."""
    offers = confirmed_offers(db, task_id)
    # Lacking a need is worse than costing more, because a limit can be raised.
    return min(offers, key=lambda one: (len(one["problems"]), one["all_in_paise"]), default=None)


def _why(best: dict[str, Any], others: list[dict[str, Any]], names: dict[str, str]) -> Any:
    """A shop that sounded cheaper than the best offer, and what is wrong with it."""
    cheaper = [
        one
        for one in others
        if one["price_paise"] < best["price_paise"]
        and (one["all_in_paise"] > best["all_in_paise"] or one["problems"])
    ]
    if not cheaper:
        return None
    one = min(cheaper, key=lambda offer: offer["price_paise"])
    return {
        "name": names[one["contact_id"]],
        "price": f"₹{with_commas(one['price_paise'])}",
        "problems": one["problems"],
        "in the end": f"₹{with_commas(one['all_in_paise'])}",
    }


# Up to this much more is worth a word, if the dearer offer comes with something better.
CLOSE = 1.15


def months_in_words(months: int) -> tuple[str, str]:
    return f"{months} month{'s' * (months != 1)} of warranty", f"{months} महीने की वारंटी"


def _gains(one: dict[str, Any], best: dict[str, Any], names: dict[str, str]) -> list[Any]:
    """What a dearer offer has that the best one lacks, in English and Hindi.

    A tester saw ₹225 called the best, while ₹245 came with a warranty that nobody mentioned."""
    more, less, name = one["terms"], best["terms"], names[best["contact_id"]]
    found = []
    if (months := more.warranty_months or 0) > (less.warranty_months or 0):
        english, hindi = months_in_words(months)
        has = less.warranty_months
        found.append(
            (
                f"gives {english}",
                f"{hindi} देते हैं",
                f"{name} {'gives' if has is not None else 'did not mention'}"
                f" {f'only {has}' if has else 'none' if has == 0 else 'one'}",
                f"{name} सिर्फ़ {has} महीने की देते हैं"
                if has
                else f"{name} वारंटी नहीं देते"
                if has == 0
                else f"{name} ने वारंटी के बारे में कुछ नहीं बताया",
            )
        )
    if less.condition() and not more.condition():
        found.append(
            (
                "sets no condition",
                "कोई शर्त नहीं रखते",
                f"{name} wants {less.condition()}",
                f"{name} का दाम {less.condition(hindi=True)} है",
            )
        )
    if more.bill and not less.bill:
        found.append(
            (
                "gives a GST bill",
                "जीएसटी बिल देते हैं",
                f"{name} {'gives none' if less.bill is False else 'did not promise one'}",
                f"{name} {'बिल नहीं देते' if less.bill is False else 'ने बिल का वादा नहीं किया'}",
            )
        )
    return found


def why_not_cheaper(best: Terms, name: str, cheaper: Terms, other: str) -> tuple[str, str]:
    """What the first choice has that the slightly cheaper shop lacks, in English and Hindi."""
    worse = [one for one in cheaper.drawbacks() if one not in best.drawbacks()]
    if worse:
        return (
            f"{other} {listed([HAS_DRAWBACK[one] for one in worse], 'and')}",
            f"{other}: {', '.join(DRAWBACKS[one][1] for one in worse)}",
        )
    if best.cost_is_known and not cheaper.cost_is_known:
        return f"{other} did not say all the extra costs", f"{other} ने ऊपर का सारा ख़र्च नहीं बताया"
    if (months := best.warranty_months or 0) > ((less := cheaper.warranty_months) or 0):
        silent = less is None
        return (
            f"{name} gives {months_in_words(months)[0]} and {other} "
            + (f"only {less}" if less else "did not mention one" if silent else "gives none"),
            f"{name} {months} महीने की वारंटी देते हैं और {other} "
            + (f"सिर्फ़ {less}" if less else "ने बताई नहीं" if silent else "वारंटी नहीं देते"),
        )
    if best.bill and not cheaper.bill:
        return (
            f"{name} promised a GST bill and {other} did not",
            f"{name} ने जीएसटी बिल का वादा किया है और {other} ने नहीं",
        )
    return f"{name} fits a little better", f"{name} थोड़ा बेहतर बैठता है"


def _cheaper(good: list[dict[str, Any]], names: dict[str, str]) -> dict[str, Any] | None:
    """An offer that also fits and costs a little less. The user always hears of it."""
    best, least = good[0], min(good, key=lambda one: one["all_in_paise"])
    if least["all_in_paise"] >= best["all_in_paise"]:
        return None
    name, other = names[best["contact_id"]], names[least["contact_id"]]
    return {
        "name": other,
        "in the end": f"₹{with_commas(least['all_in_paise'])}",
        "why": why_not_cheaper(best["terms"], name, least["terms"], other),
    }


def _instead(good: list[dict[str, Any]], names: dict[str, str]) -> dict[str, Any] | None:
    """The next offer that costs a little more and has something that the best one lacks.

    One without a drawback of its own comes first."""
    best = good[0]
    has = best["terms"].drawbacks()
    found = []
    for one in good[1:]:
        gains = _gains(one, best, names)
        lacks = one["terms"].drawbacks()
        if (len(lacks) < len(has) or gains) and one["all_in_paise"] <= best["all_in_paise"] * CLOSE:
            found.append((one, gains, [name for name in lacks if name not in has]))
    if not found:
        return None
    one, gains, worse = min(found, key=lambda other: bool(other[2]))
    return {
        "name": names[one["contact_id"]],
        "in the end": f"₹{with_commas(one['all_in_paise'])}",
        "more": one["all_in_paise"] - best["all_in_paise"],
        "terms": one["terms"],
        "gains": gains,
        "worse": worse,
    }


def _but(other: dict[str, Any], hindi: bool) -> str:
    """What the dearer offer lacks itself."""
    if not (worse := other.get("worse")):
        return ""
    if hindi:
        return f" पर {other['name']}: {', '.join(DRAWBACKS[one][1] for one in worse)}।"
    return f" But {other['name']} {listed([HAS_DRAWBACK[one] for one in worse], 'and')}."


def _trade_off(facts: dict[str, Any], hindi: bool) -> str:
    """ "City Traders costs ₹20 more and gives a warranty." The user chooses, not the code."""
    best, other = facts["best offer"], facts.get("instead")
    if not best or not other or best["terms"].drawbacks() or not other.get("gains"):
        return ""
    each = per_one(facts.get("item", ""), facts.get("job") == "repair")
    name, more = other["name"], f"₹{with_commas(other['more'])}"
    gains = other["gains"]
    if hindi:
        price = f"{each[1]}{other['in the end']} माँगते हैं"
        price += f", यानी {more} ज़्यादा" if other["more"] > 0 else ""
        return (
            f"{name} {price}, पर {' और '.join(one[1] for one in gains)}।"
            f" {' और '.join(one[3] for one in gains)}।{_but(other, hindi)}"
        )
    price = f"{other['in the end']}{each[0]}"
    price += f", {more} more," if other["more"] > 0 else ""
    return (
        f"{name} asks {price} but {' and '.join(one[0] for one in gains)}."
        f" {' and '.join(one[2] for one in gains)}.{_but(other, hindi)}"
    )


def _choice(facts: dict[str, Any], hindi: bool) -> str:
    """How to take the other offer. A plain yes is always for the best one."""
    other = facts.get("instead")
    if not facts["best offer"] or not other:
        return ""
    if hindi:
        return f"अगर आपको {other['name']} वाला ऑफ़र चाहिए, तो उनका नाम बोलिए।"
    return f"If you prefer {other['name']}, just say the name."


def listed(parts: list[str], last: str) -> str:
    return ", ".join(parts[:-1]) + (f" {last} " if parts[1:] else "") + parts[-1]


def _drawbacks(facts: dict[str, Any], hindi: bool) -> str:
    """A low price with something missing is only good news if the user knows it."""
    best, other = facts["best offer"], facts.get("instead")
    lacks = best["terms"].drawbacks() if best else []
    if not lacks:
        return ""
    if hindi:
        said = f"ध्यान दीजिए: {', '.join(DRAWBACKS[name][1] for name in lacks)}।"
    else:
        said = f"But {best['name']} {listed([HAS_DRAWBACK[name] for name in lacks], 'and')}."
    if not other:
        return said
    job = facts.get("job") == "repair"
    each = per_one(facts.get("item", ""), job)[0]
    cost = "" if job else cost_in_words(other["terms"], "Hindi" if hindi else "English")
    more = f"₹{with_commas(other['more'])}"
    if hindi:
        gap = f"सिर्फ़ {more} ज़्यादा, " if other["more"] > 0 else ""
        cost = f", {cost}" if cost else ""
        also = "".join(f" और {one[1]}" for one in other.get("gains", []))
        offer = f"{other['name']} {gap}{other['in the end']} में देते हैं{cost}{also}"
        return f"{said} {offer}।{_but(other, hindi)}"
    gap = f", only {more} more{each}" if other["more"] > 0 else ""
    price = f"{other['in the end']}{each}{f' {cost}' if cost else ''}"
    terms: Terms = other["terms"]
    good = {
        "no_bill": terms.bill and "gives a GST bill",
        "no_warranty": terms.warranty_months
        and f"gives {months_in_words(terms.warranty_months)[0]}",
        "no_delivery": terms.delivery and "delivers",
        "local_brand": terms.brand and f"has the brand {terms.brand}",
    }
    topics = {
        "no_bill": "a bill",
        "no_warranty": "a warranty",
        "no_delivery": "delivery",
        "local_brand": "the brand",
    }
    open_ones = [name for name in lacks if name not in terms.drawbacks()]
    parts = [good[name] for name in open_ones if good[name]]
    if unsaid := [topics[name] for name in open_ones if not good[name]]:
        parts.append(f"said nothing about {listed(unsaid, 'or')}")
    parts += [one[0] for one in other.get("gains", []) if one[0] not in parts]
    also = " and ".join(parts)
    return f"{said} {other['name']} comes to {price}{gap}, and {also}.{_but(other, hindi)}"


def _warranty(facts: dict[str, Any], rest: str, hindi: bool) -> str:
    """The user spoke of a warranty, so the best offer's own is told, even if nobody gave one."""
    best = facts["best offer"]
    if not best or not facts.get("wants warranty"):
        return ""
    for sentence in re.split(r"(?<=[.।]) ", rest):
        if re.search(
            "warranty|did not mention one|gives (?:none|only)|वारंटी|महीने की", sentence
        ) and (best["name"] in sentence or sentence.startswith("ध्यान दीजिए")):
            return ""  # The comparison with another shop says it already.
    months = best["terms"].warranty_months
    if months is None:
        return (
            "वारंटी के बारे में उन्होंने कुछ नहीं बताया।"
            if hindi
            else "They did not say anything about a warranty."
        )
    if not months:
        return "इसमें वारंटी नहीं है।" if hindi else "It comes without a warranty."
    english, in_hindi_words = months_in_words(months)
    return f"इसमें {in_hindi_words} है।" if hindi else f"It comes with {english}."


def _condition(facts: dict[str, Any], rest: str, hindi: bool) -> str:
    """ "440 only with 50% advance today" is not a price of 440, so the user hears both."""
    best = facts["best offer"]
    if not best or (condition := best["terms"].condition(hindi)) and condition in rest:
        return ""
    return best["terms"].needs_condition(hindi)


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
    counting = talks_that_count(db, task_id)
    confirmed = {one["conversation_id"]: one for one in confirmed_offers(db, task_id)}
    job = job_for(task["job"], task["item"])
    suppliers = []
    for row in db.execute(
        "SELECT conversations.*, contacts.name, contacts.best_time FROM conversations"
        " JOIN contacts ON contacts.id = conversations.contact_id"
        " WHERE task_id = ? AND kind = 'quote' AND contact_id NOT IN"
        " (SELECT contact_id FROM left_out WHERE task_id = ?) ORDER BY started_at",
        (task_id, task_id),
    ).fetchall():
        if row["id"] not in counting:
            continue
        offer = db.execute(
            "SELECT price_paise, delivery_date FROM offers"
            " WHERE conversation_id = ? AND valid = 1 AND confirmed = 1",
            (row["id"],),
        ).fetchone()
        offer = offer and dict(offer)
        fact = {"name": row["name"], "result": OUTCOMES[row["outcome"]]}
        if offer:
            fact |= {
                "price": f"₹{with_commas(offer['price_paise'])} {job.each}",
                "delivery": spoken_day(offer["delivery_date"]),
            }
            known = confirmed.get(row["id"])
            if known and known["all_in_paise"] != offer["price_paise"]:
                fact["in the end"] = f"₹{with_commas(known['all_in_paise'])}"
            if known and known["problems"]:
                fact["result"], fact["problems"] = LACKS_NEED, known["problems"]
            elif (known or offer | {"all_in_paise": offer["price_paise"]})["all_in_paise"] > task[
                "max_price_paise"
            ]:
                # Dubash told this supplier that the user will decide, so say it clearly.
                fact["result"] = ABOVE_LIMIT
        elif heard := db.execute(
            "SELECT price_paise, quantity, delivery_date FROM offers"
            " WHERE conversation_id = ? AND valid = 1",
            (row["id"],),
        ).fetchone():
            # The screen shows this price too, so "gave no price" would be wrong.
            if heard["price_paise"]:
                fact["unconfirmed"] = f"₹{with_commas(heard['price_paise'])}"
                if (heard["quantity"] or task["quantity"]) < task["quantity"]:
                    # The user may want to take part of the order there.
                    fact["only"] = heard["quantity"]
                elif (heard["delivery_date"] or "") > task["needed_by"]:
                    fact["late"] = spoken_day(heard["delivery_date"])
                if (least := load_terms(db, row["id"]).least) and "only" not in fact:
                    fact["least"] = least
        if not offer and (due := next_call(db, task_id, row["contact_id"])):
            fact[CALL_AGAIN] = spoken_time(due)
        suppliers.append(fact)
    need = job.need(task["quantity"], task["item"])
    needs = load_needs(db, task_id)
    facts: dict[str, Any] = {
        "job": task["job"],
        "item": task["item"],
        "wanted": f"{need} by {spoken_day(task['needed_by'])}",
        "suppliers": suppliers,
        "best offer": None,
        "wants warranty": needs.asks_warranty or bool(needs.warranty_months),
    }
    if good:
        best = good[0]
        facts["best offer"] = {
            "name": names[best["contact_id"]],
            "price": f"₹{with_commas(best['price_paise'])}",
            "total": f"₹{with_commas(best['all_in_paise'] * task['quantity'])}",
            "delivery": spoken_day(best["delivery_date"]),
            "terms": best["terms"],
        }
        if best["all_in_paise"] != best["price_paise"]:
            facts["best offer"]["in the end"] = f"₹{with_commas(best['all_in_paise'])}"
        facts["passed over"] = _why(best, list(confirmed.values()), names)
        facts["instead"] = _instead(good, names)
        facts["cheaper"] = _cheaper(good, names)
        facts["dearer but better"] = any(_gains(one, best, names) for one in good[1:])
        same = [
            names[row["contact_id"]]
            for row in good[1:]
            if (row["price_paise"], row["delivery_date"])
            == (best["price_paise"], best["delivery_date"])
        ]
        if same:
            facts["equally good"] = same
    if closest:
        facts["closest"] = {
            "name": names[closest["contact_id"]],
            "price": f"₹{with_commas(closest['all_in_paise'])}",
            "above": closest["all_in_paise"] > task["max_price_paise"],
            "problems": closest["problems"],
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
    """The suppliers who did not make the best offer. The table on the screen shows every price."""
    best, hindi = facts["best offer"], language == "Hindi"
    priced = [fact for fact in facts["suppliers"] if "price" in fact]
    lines = []
    if best:
        if len(priced) > 1:
            lines.append(_passed_over(facts, len(priced) - 1, hindi))
    elif closest := facts.get("closest"):
        lines.append(_closest(closest, len(priced), hindi))
    for fact in facts["suppliers"]:
        name, time = fact["name"], fact.get(CALL_AGAIN)
        if fact in priced:
            continue
        if fact["result"] == OUTCOMES["busy"]:
            if hindi:
                again = f" मैं {in_hindi(time)} फिर बात करूँगी।" if time else ""
                lines.append(f"{name} के पास समय नहीं था।{again}")
            else:
                again = f" I will call again at {time}." if time else ""
                lines.append(f"{name} was busy.{again}")
        elif only := fact.get("only"):
            item = facts.get("item", "")
            count, each = all_of(only, item), per_one(item)
            lines.append(
                f"{name} के पास सिर्फ़ {count[1]} हैं, {each[1].replace('के ', 'का ')}"
                f"दाम {fact['unconfirmed']}।"
                if hindi
                else f"{name} has only {count[0]}, at {fact['unconfirmed']}{each[0]}."
            )
        elif least := fact.get("least"):
            count, each = all_of(least, facts.get("item", "")), per_one(facts.get("item", ""))
            lines.append(
                f"{name} कम से कम {count[1]} बेचते हैं, {each[1].replace('के ', 'का ')}"
                f"दाम {fact['unconfirmed']}।"
                if hindi
                else f"{name} sells only {count[0]} or more, at {fact['unconfirmed']}{each[0]}."
            )
        elif late := fact.get("late"):
            lines.append(
                f"{name} ने {fact['unconfirmed']} कहा, पर {in_hindi(late)} से पहले नहीं दे सकते।"
                if hindi
                else f"{name} said {fact['unconfirmed']}, but can only do it by {late}."
            )
        elif heard := fact.get("unconfirmed"):
            lines.append(
                f"{name} ने {heard} कहा, पर उसे पक्का नहीं किया।"
                if hindi
                else f"{name} said {heard} but did not confirm it."
            )
        else:
            lines.append(f"{name} से कोई दाम नहीं मिला।" if hindi else f"{name} gave no price.")
    return " ".join(filter(None, lines))


def _passed_over(facts: dict[str, Any], others: int, hindi: bool) -> str:
    """Why the best offer is the best, although another one may sound cheaper."""
    over = facts.get("passed over")
    if cheaper := facts.get("cheaper"):
        each = per_one(facts.get("item", ""), facts.get("job") == "repair")
        if hindi:
            return (
                f"{cheaper['name']} थोड़ा सस्ता है, {each[1]}{cheaper['in the end']},"
                f" पर {cheaper['why'][1]}।"
            )
        return (
            f"{cheaper['name']} is a little cheaper, at {cheaper['in the end']}{each[0]},"
            f" but {cheaper['why'][0]}."
        )
    if not over and facts.get("instead"):
        return ""
    if not over and facts.get("dearer but better"):
        return "बाकी दाम इससे ज़्यादा हैं।" if hindi else "The other offers cost clearly more."
    if not over:
        if hindi:
            return "बाकी दाम इससे बेहतर नहीं हैं।" if others > 1 else "दूसरा दाम इससे बेहतर नहीं है।"
        return (
            "The other offers are not better." if others > 1 else "The other offer is not better."
        )
    if over["problems"]:
        problem = PROBLEMS[over["problems"][0]][hindi]
        if hindi:
            return f"{over['name']} का दाम {over['price']} था, पर वे {problem}।"
        return f"{over['name']} said {over['price']}, but {problem}."
    if hindi:
        return (
            f"{over['name']} ने {over['price']} कहा, पर जीएसटी और डिलीवरी मिलाकर वह"
            f" {over['in the end']} पड़ता है।"
        )
    return f"{over['name']} said {over['price']}, but with everything that is {over['in the end']}."


def _closest(closest: dict[str, Any], priced: int, hindi: bool) -> str:
    name, price = closest["name"], closest["price"]
    if not closest["problems"]:
        if hindi:
            return f"सबसे कम दाम {price} था, {name} से।"
        return f"The lowest price was {price}, from {name}."
    problem = PROBLEMS[closest["problems"][0]][hindi]
    if hindi:
        return f"सबसे नज़दीक {name} है, {price} पर, लेकिन वे {problem}।"
    return f"The closest is {name} at {price}, but it {problem}."


def _first_and_last(facts: dict[str, Any], language: str) -> tuple[str, str]:
    """The parts that the user decides on. Code writes them, so they are always right."""
    best = facts["best offer"]
    hindi = language == "Hindi"
    if not best:
        lacking = bool((facts.get("closest") or {}).get("problems"))
        if hindi:
            return (
                "आपकी सारी ज़रूरतें किसी ने पूरी नहीं कीं।"
                if lacking
                else "आपकी सीमा के अंदर कोई दाम नहीं मिला।",
                "आप क्या करना चाहेंगे?",
            )
        return (
            "Nobody could meet all your needs." if lacking else "No offer was within your limit.",
            "What would you like to do?",
        )
    terms = best["terms"]
    cost = cost_in_words(terms, language)
    end = best.get("in the end")
    if facts.get("job") == "repair":
        if hindi:
            return (
                f"सबसे अच्छा दाम {best['name']} का है: पूरे काम के {best['price']}, और"
                f" {in_hindi(best['delivery'])} को आ जाएँगे।",
                "अभी कुछ पक्का नहीं हुआ है। क्या मैं समय पक्का कर दूँ?",
            )
        return (
            f"The best offer is from {best['name']}: {best['price']} for the whole job,"
            f" with a visit on {best['delivery']}.",
            "Nothing is booked yet. Shall I book it?",
        )
    each = per_one(facts.get("item", ""))
    one = each[1].replace("के ", "का ")
    open_cost = []
    if terms.gst is None:
        open_cost.append(("GST", "जीएसटी")[hindi])
    if terms.delivery is None or terms.delivery_cost_is_open:
        open_cost.append(("the cost of delivery", "डिलीवरी का ख़र्च")[hindi])
    if hindi:
        first = f"सबसे अच्छा दाम {best['name']} का है: {one}{best['price']}"
        first += f", {cost}" if cost else ""
        first += f", यानी सब मिलाकर {one}{end}" if end else ""
        first += f", कुल {best['total']}, {in_hindi(best['delivery'])} तक।"
        if open_cost:
            first += f" {' और '.join(open_cost)} उन्होंने साफ़ नहीं बताया।"
        return first, "अभी कुछ पक्का नहीं हुआ है। क्या मैं आगे बढ़ूँ?"
    first = f"The best offer is from {best['name']}: {best['price']}{each[0]}"
    first += f" {cost}" if cost else ""
    first += f", so {end}{each[0]} in the end" if end else ""
    first += f", {best['total']} in all, with delivery by {best['delivery']}."
    if open_cost:
        first += f" They did not make {' and '.join(open_cost)} clear."
    return first, "Nothing is agreed yet. Shall I go ahead?"


def write_report(facts: dict[str, Any], language: str) -> str:
    """In short sentences, because it is also read aloud."""
    first, last = _first_and_last(facts, language)
    hindi = language == "Hindi"
    choice = _choice(facts, hindi)
    if choice:
        name = facts["best offer"]["name"]
        last = (
            f"अभी कुछ पक्का नहीं हुआ है। क्या मैं {name} के साथ आगे बढ़ूँ?"
            if hindi
            else f"Nothing is agreed yet. Shall I go ahead with {name}?"
        )
    parts = [_drawbacks(facts, hindi), _trade_off(facts, hindi), _others(facts, language)]
    warranty = _warranty(facts, " ".join(filter(None, parts)), hindi)
    condition = _condition(facts, " ".join(filter(None, parts)), hindi)
    return " ".join(filter(None, (first, condition, warranty, *parts, choice, last)))
