"""Reads the approved order out to the shop, and checks that the shop said yes to it.

From a real run: the shop said "yes, two minutes, what do you need?", and the model took that as
the yes to an order that it had never read out. So code writes the sentence and judges the answer.
"""

import re
import sqlite3
from dataclasses import dataclass, fields
from datetime import date
from typing import Any

from ..clock import india_today
from ..numbers import with_digits
from ..planner.days import day_named, day_said
from . import lines
from .brief import NOBODY
from .jobs import Job, count_of, job_of
from .offers import _said_yes, order_in_words, prices_given
from .prices import numbers_said
from .terms import TOPICS, Terms, load_terms, only_what_was_said
from .units import thing_of, unit_of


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


# "repair of a geyser" becomes "geyser की मरम्मत".
WORK = {
    "repair": "की मरम्मत",
    "repairing": "की मरम्मत",
    "service": "की सर्विस",
    "servicing": "की सर्विस",
    "installation": "की फ़िटिंग",
    "cleaning": "की सफ़ाई",
}
WORK_OF = re.compile(rf"(?:the )?({'|'.join(WORK)}) of (?:an? |the |my |one )?(.+)", re.IGNORECASE)
WORK_LAST = re.compile(rf"(?:the |an? )?(.+) ({'|'.join(WORK)})", re.IGNORECASE)


def wanted_in_hindi(order: Approved) -> str:
    """The order's thing in a Hindi sentence. Its name stays as the user's side wrote it."""
    if order.job.buys:
        thing = thing_of(order.item)
        if unit := unit_of(order.item):
            return f"{order.quantity} {unit.hindi} {thing}"
        return f"{thing} के {order.quantity} पीस"
    if found := WORK_OF.fullmatch(order.item):
        return f"{found[2]} {WORK[found[1].lower()]}"
    if found := WORK_LAST.fullmatch(order.item):
        return f"{found[1]} {WORK[found[2].lower()]}"
    return order.item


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
        "Hindi": f"{buyer} ने {wanted_in_hindi(order)} के लिए आपका ऑफ़र मंज़ूर किया है।"
        f" {hindi.removeprefix('जी, ')}",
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


# What may stand beside the approved numbers and terms in a yes. Any other word, such as "if",
# "advance", "old" or "next week", may be a condition, so the order is then read out again.
YES_WORDS = re.compile(
    r"(?:yes|yeah|yep|yup|ok|okay|sure|right|correct|exactly|absolutely|perfect|fine|good|great|agreed?|confirm(?:ed)?"
    r"|all|everything|both|is|are|it|it'?s|that|that'?s|this|the|a|an|of|for|in|on|by|with|at|and|i|we|you|your|my|our|will"
    r"|i'?ll|we'?ll|can|same|total|each|one|per|piece|pieces|pcs|unit|units|price|rate|amount|quantity|order|offer|deal|goods"
    r"|terms|details|rupees?|rs|day|date|months?|years?|send|sent|give|supply|deliver\w*|come|reach|ready|be|done"
    r"|included?|including|proper|of course|please|go|ahead|thanks?|thank|sir|madam|welcome"
    r"|haa?n|ji|jee|sahi|theek|thik|bilkul|ekdum|pakka|sab|hai|hain|ho|jayega|jaega|dunga|denge|bhej|ke|saath|tak|mein|hi|yeh?"
    r"|जी|हाँ|हां|हा|सही|ठीक|बिल्कुल|बिलकुल|एकदम|पक्का|पक्की|कन्फ़?र्म|मंज़ूर|मंजूर|तय|अच्छा|बढ़िया|ओके|यस|राइट"
    r"|सब|सभी|सारा|सारे|सारी|पूरा|पूरे|पूरी|कुल|टोटल|यह|ये|यही|वही|इसी|इस|उसी|आप|आपका|आपको|आपके|हम|हमारा|हमारी|मैं|मेरा|मेरी|मेरे"
    r"|का|की|के|को|में|से|पर|तक|साथ|और|भी|ही|एक|हर|प्रति|पीस|नग|है|हैं|हूँ|हूं|रहेगा|रहेगी|रहेंगे|होगा|होगी|होंगे"
    r"|दाम|भाव|रेट|क़ीमत|कीमत|रुपये|रुपए|रुपया|रु|ऑर्डर|आर्डर|माल|सामान|बात|काम|डील|ऑफ़र|ऑफर|तारीख़?|दिन|महीने?|साल"
    r"|भेज|दे|दू[ँं]ग[ाी]|देंगे|दूँ|कर|करू[ँं]ग[ाी]|करेंगे|दिया|दीजिए|दीजिये|मिल|जाएगा|जाएगी|जाएँगे|जाएंगे|जायेगा|जाएँगी"
    r"|पहुँचा|पहुंचा|पहुँच|पहुंच|आ|आऊ[ँं]ग[ाी]|हो|शामिल|जुड़ा|धन्यवाद|शुक्रिया|नमस्ते"
    r"|जल्दी|तैयार|मिलेगा|मिलेगी|मिलेंगे|पहुँचेगा|पहुँचेंगे|लिख|लगा|करो|दो|लो|फ़?ाइनल|आ[खख़]़?िरी|final|repeat|quickly|soon|dubash|बस)",
    re.IGNORECASE,
)
A_YEAR_OR_MONTH = re.compile(
    r"(?:january|february|march|april|may|june|july|august|september|october|november|december"
    r"|monday|tuesday|wednesday|thursday|friday|saturday|sunday"
    r"|जनवरी|फ़रवरी|फरवरी|मार्च|अप्रैल|मई|जून|जुलाई|अगस्त|सितंबर|अक्टूबर|नवंबर|दिसंबर"
    r"|सोमवार|मंगलवार|बुधवार|गुरुवार|शुक्रवार|शनिवार|रविवार)",
    re.IGNORECASE,
)


def _only_agrees(words: str, order: Approved) -> bool:
    """Whether nothing is left once the approved order and the words of a yes are taken out."""
    words = with_digits(words).replace("’", "'")
    for topic in TOPICS.values():
        words = re.sub(rf"(?:{topic})[\w\u0900-\u0963]*", " ", words, flags=re.IGNORECASE)
    wanted = {one.lower() for one in re.findall(r"[^\s,.()]+", f"{order.item} {order.user_name}")}
    # "काम के 680 लगेंगे". Without a number it could be a new cost, as in "delivery लगेगी".
    words = re.sub(r"(\d)\s*(?:रुपये|रुपए)?\s*लगे[\u0900-\u0963]*", r"\1", words)
    if order.job.buys:
        # "12 पंखे" for 12 ceiling fans.
        words = re.sub(rf"(?<!\d){order.quantity} [^\s,.।!?\d]+", " ", words)
    left = re.findall(r"[^\s,.।!?₹%\-:;{}()\"“”]+", words)
    return all(
        re.fullmatch(r"\d+(?:st|nd|rd|th)?", one, re.IGNORECASE)
        or YES_WORDS.fullmatch(one)
        or A_YEAR_OR_MONTH.fullmatch(one)
        or one.lower() in wanted
        for one in left
    )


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


ONE_PIECE = re.compile(r"\b(?:one|ek) (?:piece|pc|unit)\b|एक (?:पीस|नग|piece)", re.IGNORECASE)


def agrees_to_all(words: str, order: Approved) -> bool:
    """A plain yes, in which every number, day and condition is one of the approved ones."""
    if not _said_yes(words.replace("’", "'")) or not _only_agrees(words, order):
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
    if price in numbers_said(words):
        known.add(1)  # "Yes, 650 for one piece."
    elif order.quantity != 1 and order.job.buys and ONE_PIECE.search(words):
        return False  # "Yes, one piece" is no yes to 50.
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
