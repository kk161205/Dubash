"""Saves what a supplier says and answers with one move."""

import re
import sqlite3
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from ..clock import india_today, now, spoken_date, to_text
from ..db import new_id
from ..money import format_rupees, rupees_to_paise
from ..numbers import with_digits
from ..planner.days import day_said
from .jobs import BUY, Job, job_of
from .rules import (
    MAX_REPEATS,
    Limits,
    Move,
    Offer,
    Talk,
    counter_price,
    has_bad_terms,
    next_move,
)

# In a voice conversation the agent often calls again while the supplier is still speaking.
# Within this time it is the same request, not a new round of bargaining.
SAME_ROUND_SECONDS = 5

# The agent says what it heard, and these check it. "जी" alone is only politeness.
SAID_PRICE = re.compile(
    r"(?:₹|\brs\.?)\s*(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s*(?:rupees|rupaye|रुपये|रुपए|रुपया)",
    re.IGNORECASE,
)
SAID_YES = re.compile(
    r"\b(?:yes|yeah|yep|right|correct|exactly|sure|ok|okay|haan|han|sahi|theek|thik|bilkul)\b"
    r"|हाँ|हां|सही|ठीक|बिल्कुल|बिलकुल|पक्का",
    re.IGNORECASE,
)
SAID_NO = re.compile(
    r"\b(?:no|not|wrong|incorrect|nahi|nahin|galat)\b|n't\b|नहीं|नही|ग़लत|गलत", re.IGNORECASE
)
# "जी नहीं। सही दाम ₹98 है।" is a no. The full stop "।" is \u0964, so it must end the word.
STARTS_WITH_NO = re.compile(
    r"\W*(?:(?:ji|arre|sorry|जी|अरे|सॉरी)\W+)*(?:no|nahi|nahin|नहीं|नही)(?![\w\u0900-\u0963])",
    re.IGNORECASE,
)
# "OK, let me think" is not a yes, and "yes, but" changes something.
NOT_SURE = re.compile(
    r"\b(?:but|maybe|perhaps|think|later|check|lekin|magar|shayad|soch\w*|baad mein|pooch\w*)\b"
    r"|लेकिन|मगर|शायद|सोच|बाद में|पूछ",
    re.IGNORECASE,
)
# "I can't go below 680" gives 680, although it sounds like a no.
FLOOR = re.compile(
    r"\b(?:below|under|less than|lower than|beneath)\b|से (?:कम|नीचे)|\bse (?:kam|neeche)\b",
    re.IGNORECASE,
)
# "Shall I make it 700?" is an offer, but "650?" only repeats what Dubash said.
SHALL_I = re.compile(
    r"\b(?:shall|should|can) i\b|\b(?:kar|de) d(?:oo|u)n?\b|(?:कर|दे|लगा) दूँ|(?:कर|दे|लगा) दूं"
    r"|चलेगा",
    re.IGNORECASE,
)
# A point inside 84.50 does not end a sentence, and a comma inside 1,200 no clause.
SENTENCES = re.compile(r"(?:[^.।!?\n]|(?<=\d)\.(?=\d))+[.।!?\n]?")
CLAUSES = re.compile(r"(?:[^.।!?\n,]|(?<=\d)[.,](?=\d))+[.।!?\n,]?")
SAID_FINAL = re.compile(
    r"\b(?:final|last|lowest|best|less|lower|aakhri|akhri)\b"
    r"|\bfixed (?:price|rate)|\b(?:price|rate) is fixed\b"
    r"|आख़िरी|आखिरी|आख़री|अंतिम|फ़ाइनल|फाइनल|लास्ट|कम नहीं|कम नही",
    re.IGNORECASE,
)
# Said together with a price, these leave no doubt. "Best" and "less" can mean other things.
CLEARLY_FINAL = re.compile(
    r"\b(?:final|last|aakhri|akhri)\b|आख़िरी|आखिरी|आख़री|अंतिम|फ़ाइनल|फाइनल|लास्ट", re.IGNORECASE
)
# "₹760 ही लगेगा। यह आख़िरी दाम है।" says it in the next sentence.
LAST_PRICE = re.compile(
    r"\b(?:final|last|aakhri|akhri) (?:price|rate|offer|daam|dam|bhav|bhaav)\b"
    r"|(?:आख़िरी|आखिरी|आख़री|अंतिम|फ़ाइनल|फाइनल|लास्ट) (?:दाम|भाव|क़ीमत|कीमत|रेट|प्राइस|price|rate)",
    re.IGNORECASE,
)
# Dubash speaks about an offer from someone else.
OTHER_OFFER = re.compile(
    r"\b(?:another|other|better) (?:offer|supplier|shop|quote)|"
    r"(?:दूसर\S*|और) (?:सप्लायर|दुकान|जगह|ऑफ़र|ऑफर|offer|supplier)|किसी और से|someone else",
    re.IGNORECASE,
)
FOR_ALL = re.compile(r"\b(?:total|altogether|in all|kul)\b|कुल|टोटल", re.IGNORECASE)
FOR_ONE = re.compile(
    r"\b(?:each|per|apiece|one|ek)\b|प्रति|(?:एक|हर) (?:का|के|की|पीस|कुर्सी|piece)", re.IGNORECASE
)

# "One chair is 720" gives a price. "I have only one" gives a quantity.
ONLY_ONE = re.compile(r"\b(?:only|just|sirf|bas)\b|सिर्फ़|सिर्फ|केवल|बस", re.IGNORECASE)

# Words about a day. Without them, the user's own date must not be saved as the supplier's.
ABOUT_A_DAY = re.compile(
    r"\b(?:by|until|till|deliver\w*|within|days?|weeks?|tomorrow|today|come|coming|visit|tak|din|hafte|kal)\b"
    r"|तक|डिलीवर|डिलिवर|पहुँच|पहुंच|भेज|दिन|हफ|कल|परसों|आज|आऊँ|आऊं|आएँ|आएं|आ जा",
    re.IGNORECASE,
)

# "We are closed on Sunday" names a day that is not the offer.
CLOSED = re.compile(r"\b(?:closed|holiday|busy|off|band|chhutti)\b|बंद|छुट्टी|व्यस्त", re.IGNORECASE)

STAY_OPEN = " Do not call the price, the quantity or the date fine, and accept nothing."


@dataclass(frozen=True)
class DeskReply:
    move: Move
    say: str
    rival_price_paise: int | None = None

    def as_json(self) -> dict[str, object]:
        reply: dict[str, object] = {"move": self.move.value, "say": self.say}
        if self.rival_price_paise is not None:
            reply["rival_price_rupees"] = format_rupees(self.rival_price_paise)
        return reply


def load_limits(db: sqlite3.Connection, task_id: str) -> Limits:
    row = db.execute(
        "SELECT quantity, needed_by, max_price_paise FROM tasks WHERE id = ?", (task_id,)
    ).fetchone()
    return Limits(row["quantity"], date.fromisoformat(row["needed_by"]), row["max_price_paise"])


def best_rival_paise(
    db: sqlite3.Connection, task_id: str, contact_id: str, limits: Limits
) -> int | None:
    """The lowest real offer from a different supplier in the same task."""
    row = db.execute(
        "SELECT MIN(offers.price_paise) FROM offers"
        " JOIN conversations ON conversations.id = offers.conversation_id"
        " WHERE conversations.task_id = ? AND conversations.contact_id != ?"
        " AND conversations.kind = 'quote' AND offers.valid = 1 AND offers.confirmed = 1"
        " AND offers.quantity >= ? AND offers.delivery_date <= ?",
        (task_id, contact_id, limits.quantity, limits.needed_by.isoformat()),
    ).fetchone()
    return row[0]


def is_real(db: sqlite3.Connection, task_id: str) -> bool:
    """A task for real shops has no practice suppliers, so an AI's price is never told to them."""
    return bool(
        db.execute(
            "SELECT EXISTS (SELECT 1 FROM shops WHERE task_id = ?)"
            " AND NOT EXISTS (SELECT 1 FROM task_contacts WHERE task_id = ?)",
            (task_id, task_id),
        ).fetchone()[0]
    )


def best_offers(db: sqlite3.Connection, task_id: str) -> list[sqlite3.Row]:
    """Offers the user can accept, best first."""
    limits = load_limits(db, task_id)
    return db.execute(
        "SELECT offers.*, conversations.contact_id FROM offers"
        " JOIN conversations ON conversations.id = offers.conversation_id"
        " WHERE conversations.task_id = ? AND conversations.kind = 'quote'"
        " AND offers.valid = 1 AND offers.confirmed = 1 AND offers.quantity >= ?"
        " AND offers.delivery_date <= ? AND offers.price_paise <= ?"
        " ORDER BY offers.price_paise, offers.delivery_date, offers.confirmed_at",
        (task_id, limits.quantity, limits.needed_by.isoformat(), limits.max_price_paise),
    ).fetchall()


def _said_yes(words: str) -> bool:
    """At least one sentence is a plain yes, and nothing in the reply takes it back."""
    if STARTS_WITH_NO.match(words) or NOT_SURE.search(words):
        return False
    return any(
        SAID_YES.search(sentence)
        and not sentence.endswith("?")
        and not SAID_NO.search(SAID_FINAL.sub("", sentence))
        for sentence in SENTENCES.findall(words)
    )


def _amounts(words: str) -> tuple[set[int | None], set[int | None]]:
    """The prices the supplier gave, and the ones it turned down or only repeated."""
    said, refused = set(), set()
    for clause in CLAUSES.findall(words):
        amounts = {rupees_to_paise(one or two) for one, two in SAID_PRICE.findall(clause)}
        turned_down = SAID_NO.search(SAID_FINAL.sub("", clause)) and not FLOOR.search(clause)
        repeats = clause.endswith("?") and not SHALL_I.search(clause)
        no = repeats or turned_down
        (refused if no else said).update(amounts)
    return said, refused


def prices_given(words: str) -> set[int | None]:
    """The prices in the supplier's words that it really offered."""
    return _amounts(with_digits(words.replace("’", "'")))[0]


def _named_last_price(words: str, price: int | None) -> bool:
    """ "आखिरी भाव ₹760 है" is final, even if the agent forgets to say so."""
    sentences = SENTENCES.findall(words)
    for before, after in zip(sentences, sentences[1:], strict=False):
        if "?" not in before + after and _amounts(before)[0] == {price}:
            if LAST_PRICE.search(after) and not (SAID_NO.search(after) or SAID_PRICE.search(after)):
                return True
    return any(
        CLEARLY_FINAL.search(clause)
        and not clause.endswith("?")
        and not SAID_NO.search(clause)
        and price in {rupees_to_paise(one or two) for one, two in SAID_PRICE.findall(clause)}
        for clause in CLAUSES.findall(words)
    )


def rivals_told(offered: list[int], dubash: list[str]) -> list[int]:
    """The real offers that Dubash really spoke about. The desk can only ask it to."""
    spoken: set[int | None] = set()
    for text in dubash:
        if OTHER_OFFER.search(text):
            found = SAID_PRICE.findall(with_digits(text))
            spoken |= {rupees_to_paise(one or two) for one, two in found}
    return [price for price in dict.fromkeys(offered) if price in spoken]


def _only_what_was_said(heard: Offer, words: str | None, limits: Limits) -> Offer:
    """Check the agent's claims against the supplier's own words."""
    if words is None:
        return replace(heard, confirmed=False, final=False)
    words = with_digits(words.replace("’", "'"))
    said, refused = _amounts(words)
    if heard.quantity == 1 < limits.quantity and said and not ONLY_ONE.search(words):
        # The agent took "720 for one", or a price alone, as an offer of one piece.
        heard = replace(heard, quantity=None)
    price, day = heard.price_paise, heard.delivery_date
    if (
        day == limits.needed_by
        and not re.search(rf"(?<!\d){day.day}(?!\d)", words)
        and not ABOUT_A_DAY.search(words)
        and not _said_yes(words)
    ):
        # The agent filled in the date that the user needs. The supplier has not said one.
        day = None
    elif day and not (SAID_NO.search(words) or CLOSED.search(words) or "?" in words):
        # "I can come on Sunday" is Sunday, even if the agent sent the last day that suits the user.
        day = day_said(words, india_today(), day)
    if price is not None and price * limits.quantity in said:
        # "36,000 for all of them" was divided correctly by the agent.
        pass
    elif said and FOR_ALL.search(words) and not FOR_ONE.search(words):
        # A total is not the price of one piece, so Dubash asks for that.
        price = None
    elif len(said) == 1:
        price = said.pop()
    elif price in refused - said:
        # "650 is not possible" is not an offer of 650.
        price = None
    return replace(
        heard,
        price_paise=price,
        delivery_date=day,
        confirmed=heard.confirmed and _said_yes(words),
        final=(heard.final and bool(SAID_FINAL.search(words)))
        or (price is not None and _named_last_price(words, price)),
    )


def _save(
    db: sqlite3.Connection, conversation_id: str, heard: Offer, original_words: str | None
) -> tuple[str, Offer]:
    """Save the offer, and return it as the desk understands it.

    An offer counts as confirmed only if Dubash was told to repeat these same terms, so
    the agent cannot skip repeating them back. New terms replace the older offer.
    """
    moment = to_text(now())
    previous = db.execute(
        "SELECT *, EXISTS (SELECT 1 FROM desk_moves WHERE offer_id = offers.id"
        " AND move = 'REPEAT_BACK') AS repeated,"
        " (SELECT move FROM desk_moves WHERE conversation_id = offers.conversation_id"
        " ORDER BY rowid DESC LIMIT 1) AS last_move"
        " FROM offers WHERE conversation_id = ? AND valid = 1",
        (conversation_id,),
    ).fetchone()
    if previous and heard.has_missing_terms:
        # "I can do 680" changes the price and leaves the other terms as they were.
        known = date.fromisoformat(previous["delivery_date"]) if previous["delivery_date"] else None
        heard = replace(
            heard,
            price_paise=heard.price_paise or previous["price_paise"],
            quantity=heard.quantity or previous["quantity"],
            delivery_date=heard.delivery_date or known,
        )
    if (
        previous
        and heard.price_paise is not None
        and previous["price_paise"] is not None
        and heard.price_paise != previous["price_paise"]
        and heard.price_paise == previous["price_paise"] // 100 * 100
        and not SAID_PRICE.search(with_digits(original_words or ""))
    ):
        # The agent dropped the paise of 84.50. The supplier has named no new price.
        heard = replace(heard, price_paise=previous["price_paise"])
    delivery = heard.delivery_date.isoformat() if heard.delivery_date else None
    terms = (heard.price_paise, heard.quantity, delivery)
    if previous and terms == tuple(
        previous[name] for name in ("price_paise", "quantity", "delivery_date")
    ):
        # The agent sometimes hears a clear yes to its repeat and forgets to say so.
        # The words must be new, because it can call again about the same sentence.
        answered_yes = (
            previous["last_move"] == Move.REPEAT_BACK
            and original_words is not None
            and original_words != previous["original_words"]
            and _said_yes(original_words.replace("’", "'"))
        )
        confirmed = bool(previous["confirmed"]) or (
            (heard.confirmed or answered_yes)
            and bool(previous["repeated"])
            and not heard.has_missing_terms
        )
        final = bool(previous["final"]) or heard.final
        db.execute(
            "UPDATE offers SET confirmed = ?, final = ?,"
            " confirmed_at = CASE WHEN ? THEN COALESCE(confirmed_at, ?) END,"
            " original_words = CASE WHEN confirmed THEN original_words"
            " ELSE COALESCE(?, original_words) END WHERE id = ?",
            (confirmed, final, confirmed, moment, original_words, previous["id"]),
        )
        return previous["id"], Offer(*_terms(heard), confirmed, final)
    if previous and previous["final"] and heard.price_paise == previous["price_paise"]:
        # A new date does not reopen a price that was already the last one.
        heard = replace(heard, final=True)
    db.execute("UPDATE offers SET valid = 0 WHERE conversation_id = ?", (conversation_id,))
    offer_id = new_id("offer")
    db.execute(
        "INSERT INTO offers (id, conversation_id, price_paise, quantity, delivery_date,"
        " confirmed, final, original_words, created_at) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?)",
        (offer_id, conversation_id, *terms, heard.final, original_words, moment),
    )
    return offer_id, Offer(*_terms(heard), False, heard.final)


def _terms(offer: Offer) -> tuple[int | None, int | None, date | None]:
    return offer.price_paise, offer.quantity, offer.delivery_date


def _ask_lower(limits: Limits, offer: Offer, asks: int, item: str, job: Job) -> str:
    """Each request has a new, honest reason."""
    counter = counter_price(offer.price_paise, asks)
    calm = " Do not thank them for the price, repeat it back or accept it."
    if counter is None:
        return (
            f"Ask kindly what their very last price is for this {'order' if job is BUY else 'job'}."
            + calm
        )
    price = f"{format_rupees(counter)} rupees {job.each}"
    if asks == 0:
        return (
            f"Bargain. Say that {job.first_reason.format(quantity=limits.quantity, item=item)},"
            f" and ask if {price} is possible." + calm
        )
    reason = job.second_reason.format(quantity=limits.quantity, item=item)
    return f"Keep bargaining. Say that {reason}, and ask if they can come to {price}." + calm


def _wording(
    move: Move,
    limits: Limits,
    offer: Offer,
    rival_paise: int | None,
    item: str,
    asks: int,
    job: Job,
) -> str:
    """What the agent is told. It must never hint at the user's limit."""
    if move is Move.ASK_MISSING:
        missing = [
            name
            for name, value in (
                (f"what {job.price_name} is", offer.price_paise),
                (f"if they can supply all {limits.quantity} pieces", offer.quantity),
                (job.ask_day, offer.delivery_date),
            )
            if value is None
        ]
        return f"Ask politely {' and '.join(missing)}." + STAY_OPEN
    if move is Move.REPEAT_BACK:
        terms = job.repeat.format(
            price=format_rupees(offer.price_paise),
            quantity=offer.quantity,
            item=item,
            day=spoken_date(offer.delivery_date),
        )
        return (
            f"Repeat this back and ask if it is right: {terms}."
            " They must clearly say yes. When they answer, call record_offer again."
        )
    if move is Move.ASK_TERMS:
        can_do = job.can_do.format(quantity=limits.quantity, day=spoken_date(limits.needed_by))
        return f"Ask politely if they {can_do}. Do not talk about the price now." + STAY_OPEN
    if move is Move.MENTION_RIVAL:
        return (
            f"There is another offer at {format_rupees(rival_paise)} rupees {job.each}."
            " Ask kindly if they can do better. Do not say who made it, and do not thank"
            " them for the price."
        )
    if move is Move.ASK_LOWER:
        return _ask_lower(limits, offer, asks, item, job)
    if move is Move.HOLD:
        return (
            "Thank them, say you will tell the user and come back to them, and say goodbye."
            ' Do not agree to buy. In the same reply, call finish_conversation with "offer".'
        )
    if offer.price_paise and not has_bad_terms(limits, offer):
        # They may have agreed to the very price that Dubash named, so a flat no is unfair.
        return (
            "Thank them for their time, say that you will tell the user and the user will decide,"
            " and say goodbye. Do not say if the price is good or bad, promise a call or agree to"
            " buy. Never mention a budget or a limit. In the same reply, call finish_conversation"
            ' with "no_offer".'
        )
    return (
        "Thank them warmly for their time, say only that it will not work out this time, and"
        " say goodbye. Give no reason. Never mention a price,"
        " a budget or a limit."
        ' In the same reply, call finish_conversation with "no_offer".'
    )


def _talk_so_far(
    db: sqlite3.Connection, conversation: sqlite3.Row, offer: Offer
) -> tuple[Talk, bool]:
    """What was already asked, and whether this is the same round of bargaining."""
    asks = db.execute(
        "SELECT desk_moves.move, desk_moves.created_at, offers.price_paise FROM desk_moves"
        " JOIN offers ON offers.id = desk_moves.offer_id"
        " WHERE desk_moves.conversation_id = ? AND move IN ('ASK_LOWER', 'MENTION_RIVAL')"
        " ORDER BY desk_moves.rowid",
        (conversation["id"],),
    ).fetchall()
    counter = None
    lower = [ask["price_paise"] for ask in asks if ask["move"] == Move.ASK_LOWER]
    if lower:
        counter = counter_price(lower[-1], len(lower) - 1)
    same_round = (
        conversation["session_type"] == "voice"
        and bool(asks)
        and asks[-1]["price_paise"] == offer.price_paise
        and asks[-1]["move"] == Move.ASK_LOWER
        and not offer.final
        and now() - datetime.fromisoformat(asks[-1]["created_at"])
        < timedelta(seconds=SAME_ROUND_SECONDS)
    )
    talk = Talk(
        terms_asks=conversation["terms_asks"],
        price_asks=conversation["price_asks"],
        lowest_rival_told=conversation["lowest_rival_told"],
        asks_at_this_price=sum(ask["price_paise"] == offer.price_paise for ask in asks),
        last_counter=counter,
    )
    return talk, same_round


def _just_asked_terms(db: sqlite3.Connection, conversation: sqlite3.Row) -> bool:
    last = db.execute(
        "SELECT move, created_at FROM desk_moves WHERE conversation_id = ?"
        " ORDER BY rowid DESC LIMIT 1",
        (conversation["id"],),
    ).fetchone()
    return (
        conversation["session_type"] == "voice"
        and last is not None
        and last["move"] == Move.ASK_TERMS
        and now() - datetime.fromisoformat(last["created_at"])
        < timedelta(seconds=SAME_ROUND_SECONDS)
    )


def _just_told_rival(db: sqlite3.Connection, conversation: sqlite3.Row, offer: Offer) -> bool:
    last = db.execute(
        "SELECT desk_moves.move, desk_moves.created_at, offers.price_paise FROM desk_moves"
        " JOIN offers ON offers.id = desk_moves.offer_id"
        " WHERE desk_moves.conversation_id = ? ORDER BY desk_moves.rowid DESC LIMIT 1",
        (conversation["id"],),
    ).fetchone()
    return (
        conversation["session_type"] == "voice"
        and last is not None
        and last["move"] == Move.MENTION_RIVAL
        and last["price_paise"] == offer.price_paise
        and now() - datetime.fromisoformat(last["created_at"])
        < timedelta(seconds=SAME_ROUND_SECONDS)
    )


def record_offer(
    db: sqlite3.Connection,
    conversation: sqlite3.Row,
    heard: Offer,
    original_words: str | None = None,
) -> DeskReply:
    """Call inside a transaction, so two suppliers cannot change the picture midway."""
    limits = load_limits(db, conversation["task_id"])
    job = job_of(db, conversation["task_id"])
    if job is not BUY:
        heard = replace(heard, quantity=limits.quantity)
    heard = _only_what_was_said(heard, original_words, limits)
    if heard.quantity is not None and heard.quantity > limits.quantity:
        # "I have 200" means enough for this order. The repeat asks about the order itself.
        heard = replace(heard, quantity=limits.quantity)
    offer_id, offer = _save(db, conversation["id"], heard, original_words)
    item = db.execute("SELECT item FROM tasks WHERE id = ?", (conversation["task_id"],)).fetchone()[
        "item"
    ]
    talk, same_round = _talk_so_far(db, conversation, offer)
    if same_round:
        asks = talk.price_asks - 1
        return DeskReply(
            Move.ASK_LOWER, _wording(Move.ASK_LOWER, limits, offer, None, item, asks, job)
        )
    rival = best_rival_paise(db, conversation["task_id"], conversation["contact_id"], limits)
    if rival is not None and _just_told_rival(db, conversation, offer):
        # The agent saved the same sentence twice, and has not said the other offer yet.
        return DeskReply(
            Move.MENTION_RIVAL,
            _wording(Move.MENTION_RIVAL, limits, offer, rival, item, talk.price_asks, job),
            rival,
        )
    move = next_move(limits, talk, offer, rival)
    if move is Move.DECLINE and _just_asked_terms(db, conversation):
        # The same sentence again. They have not answered yet.
        return DeskReply(
            Move.ASK_TERMS, _wording(Move.ASK_TERMS, limits, offer, None, item, 0, job)
        )
    if move is Move.REPEAT_BACK:
        repeats = db.execute(
            "SELECT COUNT(*) FROM desk_moves WHERE offer_id = ? AND move = 'REPEAT_BACK'",
            (offer_id,),
        ).fetchone()[0]
        if repeats >= MAX_REPEATS:
            # They never said yes. The offer stays unconfirmed, so nobody can use it.
            move = Move.HOLD
    told = rival if move is Move.MENTION_RIVAL else None
    db.execute(
        "UPDATE conversations SET terms_asks = terms_asks + ?, price_asks = price_asks + ?,"
        " lowest_rival_told = COALESCE(?, lowest_rival_told) WHERE id = ?",
        (move is Move.ASK_TERMS, move is Move.ASK_LOWER, told, conversation["id"]),
    )
    db.execute(
        "INSERT INTO desk_moves VALUES (?, ?, ?, ?, ?, ?)",
        (new_id("move"), conversation["id"], offer_id, move.value, told, to_text(now())),
    )
    return DeskReply(move, _wording(move, limits, offer, rival, item, talk.price_asks, job), told)
