"""Saves what a supplier says and answers with one move."""

import json
import math
import re
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any

from ..clock import india_today, now, spoken_date, to_text
from ..db import new_id
from ..dozens import one_of_a_dozen, pieces_in_dozens
from ..money import format_rupees, rupees_to_paise
from ..numbers import with_digits
from ..planner.days import day_named, day_relative, day_said, day_within, weekday_named
from . import lines
from .brief import NOBODY
from .conditions import conditions_said
from .jobs import Job, Reason, count_of, job_of, together, true_reasons
from .prices import advances, charges, mark_small_prices, numbers_said, with_rupees
from .rules import (
    MAX_REPEATS,
    REASONS_AT_FIRST,
    Limits,
    Move,
    Offer,
    Talk,
    asks_for_last_price,
    has_bad_terms,
    next_move,
)
from .said_prices import after_discount, cut_from, gst_apart, price_for
from .terms import (
    ONLY_A_SLIP,
    REST_INCLUDED,
    SHARE,
    TOPICS,
    Needs,
    Terms,
    add_terms,
    load_needs,
    load_terms,
    only_what_was_said,
    questions,
)
from .units import per_one

# In a voice conversation the agent often calls again while the supplier is still speaking.
# Within this time it is the same request, not a new round of bargaining.
SAME_ROUND_SECONDS = 5

# The agent says what it heard, and these check it. "जी" alone is only politeness.
SAID_PRICE = re.compile(
    r"(?:₹|\brs\.?)\s*(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s*(?:rupees|rupaye|रुपये|रुपए|रुपया)",
    re.IGNORECASE,
)
SAID_YES = re.compile(
    r"\b(?:yes|yeah|yep|right|correct|exactly|sure|ok|okay|haan|han|sahi|theek|thik|bilkul|pakka)\b"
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
    r"|आख़िरी|आखिरी|आख़री|अंतिम|शेवटच\S*|फ़ाइनल|फाइनल|(?<!प्)लास्ट|कम नहीं|कम नही",
    re.IGNORECASE,
)
# Said together with a price, these leave no doubt. "Best" and "less" can mean other things.
CLEARLY_FINAL = re.compile(
    r"\b(?:final|last|aakhri|akhri)\b|आख़िरी|आखिरी|आख़री|अंतिम|शेवटच\S*|फ़ाइनल|फाइनल|(?<!प्)लास्ट",
    re.IGNORECASE,
)
# "₹760 ही लगेगा। यह आख़िरी दाम है।" says it in the next sentence.
LAST_PRICE = re.compile(
    r"\b(?:final|last|aakhri|akhri) (?:price|rate|offer|daam|dam|bhav|bhaav)\b"
    r"|(?:आख़िरी|आखिरी|आख़री|अंतिम|शेवटच\S*|फ़ाइनल|फाइनल|(?<!प्)लास्ट)"
    r" (?:दाम|भाव|क़ीमत|कीमत|रेट|प्राइस|price|rate)",
    re.IGNORECASE,
)
# Dubash speaks about an offer from someone else.
OTHER_OFFER = re.compile(
    r"\b(?:another|other|better) (?:offer|supplier|shop|quote)|"
    r"(?:दूसर\S*|और) (?:सप्लायर|दुकान|जगह|ऑफ़र|ऑफर|offer|supplier)|किसी और से|someone else",
    re.IGNORECASE,
)
# "Others sell for 550", "the market price is 550" and "I pay 400 myself" are not offers.
NOT_THEIRS = re.compile(
    r"\b(?:others?|other (?:shops?|people)|elsewhere|everyone|everybody|competitors?|online|amazon"
    r"|flipkart|mrp|market|bazaa?r|nearby shops?|next door"
    r"|costs? (?:me|us)|(?:i|we) (?:pay|paid|buy|bought)|my (?:own )?(?:cost|purchase)"
    r"|doosr[ae]|dusr[ae]|dusron|baaki|baki (?:log|dukan\w*)|sab log|mujhe (?:khud )?padta)\b"
    r"|दूसरे (?:लोग|दुकान|सब)|दूसर(?:ों|ी दुकान)|दूसरे\b|औरों|बाकी (?:लोग|दुकान|सब)|सब लोग|बाज़ार|बाजार|मार्केट"
    r"|ऑनलाइन|एमआरपी|मेरी (?:ख़रीद|खरीद|लागत)|(?:मुझे|हमें) (?:ख़ुद |खुद |ही )*(?:\S+ )?"
    r"(?:₹\S+ )?(?:में |का )?पड़|इतर|बाकीचे",
    re.IGNORECASE,
)
IN_THE_PAST = re.compile(
    r"\b(?:was|were|used to|had been|earlier|previously|last (?:week|month|year|time|season)"
    r"|yesterday|tha|thi|pehle|pichhl[ei])\b|(?:था|थी|थे|पहले|पिछल[ेी])(?![\u0900-\u0963])",
    re.IGNORECASE,
)
REPEATS_ITSELF = re.compile(r"\b(?:said|told|bola|kaha)\b|बोला|कहा|बताया", re.IGNORECASE)
# "The market is 550 but I will give it for 480": the shop's own part starts here.
OWN_PART = re.compile(
    r"\s(?=(?:but|so|lekin|par|magar|main|mai|hum|i|we|isliye)\b|लेकिन|मगर|पर |मैं |हम |इसलिए|आपको )",
    re.IGNORECASE,
)
# "If you have a better price, tell me, and I will give a big discount."
WANTS_RIVAL = re.compile(
    r"\b(?:better|lower|cheaper|other|another) (?:price|rate|offer|quote)\b"
    r"|\b(?:sasta|kam) (?:rate|daam|bhav|price)\b[^.?!]*\bmila\b"
    r"|(?:बेहतर|कम|सस्ता|दूसरा|और कोई|कोई और) (?:भाव|दाम|रेट|ऑफ़र|ऑफर|कीमत|क़ीमत|price|rate|offer)"
    r"[^।?!]*(?:है|हो|मिला|मिले)",
    re.IGNORECASE,
)
INVITES = re.compile(
    r"\b(?:if|tell|show|do you have|agar|bata\w*|dikha\w*)\b|अगर|बता|दिखा|क्या", re.IGNORECASE
)
# They are in a hurry, or tired of the bargain.
LOSES_PATIENCE = re.compile(
    r"\b(?:insult\w*|wast(?:e|ing)|no time"
    r"|(?:already|just) (?:told|said)|i (?:told|said)|again and again|how many times|leave it"
    r"|(?:price|rate) (?:is )?fix(?:ed)?|fixed (?:price|rate)|lena h(?:ai|o) toh?|bol diya"
    r"|bata diya|keh diya|baa?r baa?r|(?:time|samay) nahi\w*)\b"
    r"|(?:टाइम|समय|वक़्त|वक्त|time) नहीं|लेना (?:है|हो) तो|(?:बोल|बता|कह) दिया|बार[- ]बार"
    r"|फिर भी|रेट फ़?िक्स|फिक्स रेट"
    r"|दिमाग़|दिमाग|परेशान",
    re.IGNORECASE,
)
# Shops say this all day. It means something only next to a no.
IN_A_RUSH = re.compile(
    r"\b(?:hurry|quick(?:ly)?|be fast|(?:customers?|people) (?:are )?waiting|rush|busy|jaldi|bheed"
    r"|line lagi)\b"
    r"|जल्दी|(?:लोग|ग्राहक|कस्टमर) (?:खड़|बैठ|आ रह|इंतज़ार)|भीड़|(?:wait|इंतज़ार|इंतजार) (?:कर|kar)"
    r"|रश|बिज़ी|बिजी|व्यस्त|लाइन लगी",
    re.IGNORECASE,
)
# "It does not break quickly", "order quickly", "tell me quickly".
NOT_THE_CALL = re.compile(
    r"\b(?:kharab|nikal\w*|order\w*|bata\w*|tell|break\w*|wear\w*|khatam|sell\w*|bik\w*)\b"
    r"|ख़राब|खराब|निकाल|निकल|ऑर्डर|बता|ख़त्म|खत्म|बिक|टूट",
    re.IGNORECASE,
)
SENDS_IT = re.compile(
    r"\b(?:deliver\w*|send|sent|reach|bhej\w*|pahunch\w*)\b|डिलीवर|भेज|पहुँच|पहुंच", re.IGNORECASE
)
FOR_ALL = re.compile(
    r"\b(?:total|altogether|in all|kul|for both|for the (?:full |whole )?lot"
    r"|dono (?:ke|ka))\b|दोनों (?:के|का)|(?<![\u0900-\u0963])कुल|टोटल|\bfor all\b"
    r"|\b(?:sab|sabhi|poore|pure)(?: \d+)?"
    r"(?: (?:pieces?|kgs?|kilo|lit(?:re|er)s?|met(?:re|er)s?|bags?|bori))? (?:ke|ka)\b"
    r"|(?:पूरे|सब|सभी)(?: \d+)?(?: (?:पीस|किलो|लीटर|मीटर|बोरी))? (?:के|का)(?![\u0900-\u0963])",
    re.IGNORECASE,
)
# "One is 38,000 for all of them": the number belongs to all, whatever else is said.
ALL_COST = re.compile(
    r"₹(\d+(?:,\d+)*)\s*(?:ही |hi )?(?:for (?:all|everything|both|the (?:full |whole )?lot)\b"
    r"|(?:poore|pure|sab) (?:ke|ka)\b"
    r"|(?:पूरे|सब|सभी) (?:के|का)(?![\u0900-\u0963]))(?!\s*(?:लिए|liye))",
    re.IGNORECASE,
)
# "₹600 सब का same rate है" is the price of each.
SAME_FOR_EACH = re.compile(
    r"\b(?:same|each|apiece|colou?rs?|sizes?|models?|types?|ek hi|yahi)\b"
    r"|यही|एक ही|एक (?:जैसा|समान)|हर |रंग|कलर|साइज़|साइज|सेम|मॉडल|वैरायटी",
    re.IGNORECASE,
)
FOR_ALL_KINDS = re.compile(
    r"(?:for all|sab(?:hi)?|सब|सभी)(?: (?:ke|ka|के|का|liye|लिए))*[\s,]+"
    r"(?:colou?rs?|sizes?|models?|types?|रंग|कलर|साइज़|साइज|मॉडल|same|सेम|एक ही)",
    re.IGNORECASE,
)
FOR_ONE = re.compile(
    r"\b(?:each|per|apiece|one|ek)\b|प्रति|(?:एक|हर) (?:का|के|की|पीस|कुर्सी|piece)", re.IGNORECASE
)

# "One chair is 720" gives a price. "I have only one" gives a quantity.
ONLY_ONE = re.compile(
    r"(?:\b(?:only|just|sirf|bas)\b|सिर्फ़|सिर्फ|केवल|बस)\s+(?:have\s+)?(?:1|one|ek|एक)(?![\w\u0900-\u0963])"
    r"(?!\s*(?:pieces?|pcs?|पीस)?\s*(?:for|ka|ke|ki|का|के|की|at)(?![\w\u0900-\u0963]))"
    r"|(?<![\w\u0900-\u0963])(?:1|one|ek|एक)\s+(?:hi\b|left|ही|बच|पड़)",
    re.IGNORECASE,
)

# A count under 100 that is not in digits, such as "only thirty five" or "पैंतीस हैं".
COUNT_IN_WORDS = re.compile(
    r"\b(?:only|just|sirf|bas|half|aadh\w*|have|left|bach\w*|pad[ei])\b|सिर्फ़|सिर्फ|केवल|(?<![\u0900-\u0963])बस|(?<![\u0900-\u0963])आध|बच|पड़[ेी]",
    re.IGNORECASE,
)

# Words about a day. Without them, the user's own date must not be saved as the supplier's.
ABOUT_A_DAY = re.compile(
    r"\b(?:by|until|till|within|days?|weeks?|tomorrow|today|come|coming|visit|tak|din|hafte|kal)\b"
    r"|(?<![\u0900-\u0963])(?:तक|दिन|कल|आज)|हफ|परसों|आऊँ|आऊं|आएँ|आएं|आ जा|उद्या|परवा"
    # "I will deliver" agrees to the day that was asked. "Delivery is extra" says nothing about it.
    r"|\b(?:will|can|we|i)(?:'ll)?\b[^.?!]*\bdeliver\w*"
    r"|\bdeliver\w* (?:is |will be )?(?:possible|done|on time)"
    r"|\bdeliver\w* (?:ho|kar|kr|mil|de)\b"
    r"|(?:डिलीवर\S*|डिलिवर\S*|भेज|पहुँच|पहुंच|पोहोच|पाठव)[^।?!]*(?:हो|कर|मिल|द[ेूी]|जाए|जाऊ)",
    re.IGNORECASE,
)

# "It comes from another city, it will take some days" may be too late, so it answers no day.
VAGUE_WAIT = re.compile(
    r"\b(?:some|few|couple of|several|many) (?:more )?(?:days?|weeks?|time)\b"
    r"|\btakes? (?:some |a little |a bit of )?(?:time|long)\b|\ba (?:while|bit late)\b"
    r"|\bk(?:u|oo)ch (?:din|time|hafte|samay)\b|\b(?:time|samay|der) (?:to |toh )?lag\w*"
    r"|\b(?:from|in) (?:another|a different|other) (?:city|town|state)\b"
    r"|\bout of (?:stock|station)\b"
    r"|\bdoosr[ei] (?:sheh?a?r|city|jagah)\b"
    r"|कुछ (?:दिन|टाइम|हफ़्ते|हफ्ते|समय|वक़्त|वक्त)|(?:टाइम|समय|वक़्त|वक्त|देर) (?:तो )?लग"
    r"|दूसरे (?:शहर|सिटी)|दूसरी (?:सिटी|जगह)|बाहर से (?:आ|मँगा|मंगा)",
    re.IGNORECASE,
)

IN_SO_MANY_DAYS = re.compile(r"\d\s*(?:days?|din|weeks?|hafte)\b|\d\s*(?:दिन|हफ़्ते|हफ्ते)", re.I)

# "We are closed on Sunday" names a day that is not the offer.
CLOSED = re.compile(
    r"\b(?:closed|holiday|busy|off|band|chhutti)\b|(?<![\u0900-\u0963])बंद|छुट्टी|व्यस्त", re.IGNORECASE
)

# "हाँ जी, बोलिए" only means that they are listening.
GO_ON = re.compile(
    r"\b(?:tell me|go on|go ahead|speak|listening|bolo|boliye|bataiye|batao|suno|kahiye)\b"
    r"|बोलिए|बोलिये|बोलो|बताइए|बताइये|बताओ|कहिए|कहिये|कहो|सुन रह|सुनाइए|(?<![\u0900-\u0963])आगे",
    re.IGNORECASE,
)
CLEAR_YES = re.compile(
    r"\b(?:correct|right|exactly|sahi|pakka)\b|सही|पक्का|बिल्कुल|बिलकुल", re.IGNORECASE
)
# What makes a price the last one. "I can't do less" is only the first no of a bargain.
CALLS_IT_FINAL = re.compile(
    r"\b(?:final|last|lowest|aakhri|akhri)\b|\bfixed (?:price|rate)"
    r"|\b(?:price|rate) (?:is |ek ?dum )?fix(?:ed)?\b|रेट फ़?िक्स"
    r"|आख़िरी|आखिरी|आख़री|अंतिम|शेवटच\S*|फ़ाइनल|फाइनल|(?<!प्)लास्ट",
    re.IGNORECASE,
)

STAY_OPEN = " Do not call the price, the quantity or the date fine, and accept nothing."


@dataclass(frozen=True)
class DeskReply:
    move: Move
    say: str
    rival_price_paise: int | None = None
    # The same move in natural Hindi, if code knows better words than the model.
    hindi: str | None = None
    english: str | None = None

    def as_json(self) -> dict[str, object]:
        reply: dict[str, object] = {"move": self.move.value, "say": self.say}
        if self.rival_price_paise is not None:
            reply["rival_price_rupees"] = format_rupees(self.rival_price_paise)
        return reply


def load_limits(db: sqlite3.Connection, task_id: str) -> Limits:
    row = db.execute(
        "SELECT quantity, needed_by, max_price_paise FROM tasks WHERE id = ?", (task_id,)
    ).fetchone()
    return Limits(
        row["quantity"],
        date.fromisoformat(row["needed_by"]),
        row["max_price_paise"],
        load_needs(db, task_id),
    )


def best_rival(
    db: sqlite3.Connection,
    task_id: str,
    contact_id: str,
    limits: Limits,
    terms: Terms,
    price_paise: int | None,
) -> tuple[int, Terms] | None:
    """The best real offer from a different supplier in the same task, and what it includes.

    It counts only if it is cheaper in the end too, with GST and delivery. Another would sound
    cheaper than it is.
    """
    rows = db.execute(
        "SELECT offers.price_paise, conversations.id FROM offers"
        " JOIN conversations ON conversations.id = offers.conversation_id"
        " WHERE conversations.task_id = ? AND conversations.contact_id != ?"
        " AND conversations.kind = 'quote' AND offers.valid = 1 AND offers.confirmed = 1"
        " AND offers.quantity >= ? AND offers.delivery_date <= ?",
        (task_id, contact_id, limits.quantity, limits.needed_by.isoformat()),
    ).fetchall()
    found = []
    for row in rows:
        if price_paise is not None and row["price_paise"] >= price_paise:
            continue
        theirs = load_terms(db, row["id"])
        same = (theirs.gst, theirs.delivery) == (terms.gst, terms.delivery) != ("extra", "extra")
        everything = theirs.gst == "included" and theirs.delivery == "included"
        cost = theirs.all_in(row["price_paise"], limits.quantity)
        cheaper = (
            price_paise is not None
            and theirs.cost_is_known
            and "none" not in (theirs.delivery, terms.delivery)
            and cost < terms.all_in(price_paise, limits.quantity)
        )
        if (everything or same or cheaper) and not theirs.problems(limits.needs):
            found.append((cost, row["price_paise"], theirs))
    if not found:
        return None
    _, price, theirs = min(found, key=lambda one: one[:2])
    return price, theirs


def is_real(db: sqlite3.Connection, task_id: str) -> bool:
    """A task for real shops has no practice suppliers, so an AI's price is never told to them."""
    return bool(
        db.execute(
            "SELECT EXISTS (SELECT 1 FROM shops WHERE task_id = ?)"
            " AND NOT EXISTS (SELECT 1 FROM task_contacts WHERE task_id = ?)",
            (task_id, task_id),
        ).fetchone()[0]
    )


# Offers this close to the lowest count as equal in price, so that more for the money wins.
NEARLY_THE_SAME = 1.03


def talks_that_count(db: sqlite3.Connection, task_id: str) -> set[str]:
    """One talk for each shop: the newest one, or the newest with a confirmed offer.

    A second call that brings nothing must not lose the offer from the first."""
    counting: dict[str, sqlite3.Row] = {}
    for row in db.execute(
        "SELECT id, contact_id, state, EXISTS (SELECT 1 FROM offers WHERE conversation_id ="
        " conversations.id AND valid = 1 AND confirmed = 1) AS confirmed"
        " FROM conversations WHERE task_id = ? AND kind = 'quote' ORDER BY rowid",
        (task_id,),
    ):
        before = counting.get(row["contact_id"])
        if row["confirmed"] or not (before and before["confirmed"]):
            counting[row["contact_id"]] = row
    return {row["id"] for row in counting.values()}


def ask_again_about(db: sqlite3.Connection, offer_id: str, conversation_id: str) -> None:
    """The second call begins where the first ended. The first offer stays valid by itself."""
    old = db.execute("SELECT * FROM offers WHERE id = ?", (offer_id,)).fetchone()
    db.execute(
        "INSERT INTO offers (id, conversation_id, price_paise, quantity, delivery_date,"
        " original_words, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            new_id("offer"),
            conversation_id,
            old["price_paise"],
            old["quantity"],
            old["delivery_date"],
            old["original_words"],
            to_text(now()),
        ),
    )
    db.execute(
        "INSERT INTO offer_terms SELECT ?, terms FROM offer_terms WHERE conversation_id = ?",
        (conversation_id, old["conversation_id"]),
    )
    # They have already bargained once, so one kind question is all. In text the opening asks it.
    db.execute(
        "UPDATE conversations SET impatient_after = 0, price_asks = session_type = 'text'"
        " WHERE id = ?",
        (conversation_id,),
    )


def second_opening(db: sqlite3.Connection, conversation_id: str) -> dict[str, str] | None:
    """The first words of a second call, with the one thing it is for. Nothing in it is invented."""
    row = db.execute(
        "SELECT conversations.task_id, contact_id, tasks.item, tasks.user_name, offers.price_paise,"
        " offers.quantity FROM conversations JOIN tasks ON tasks.id = conversations.task_id"
        " JOIN offers ON offers.id = conversations.improves_offer WHERE conversations.id = ?",
        (conversation_id,),
    ).fetchone()
    if row is None:
        return None
    limits, job = load_limits(db, row["task_id"]), job_of(db, row["task_id"])
    terms = load_terms(db, conversation_id)
    found = best_rival(db, row["task_id"], row["contact_id"], limits, terms, row["price_paise"])
    rival = found and found[0]
    price, wanted = format_rupees(row["price_paise"]), count_of(row["quantity"], row["item"])
    known = row["user_name"] != NOBODY
    better = rival is not None and rival < row["price_paise"]
    if better:
        db.execute(
            "UPDATE conversations SET lowest_rival_told = ? WHERE id = ?", (rival, conversation_id)
        )
    other = format_rupees(rival) if better else ""
    also = lines.rival_terms(found[1], terms) if found else ("", "")
    who = row["user_name"] if known else "My customer"
    each = job.each if job.buys else "for the whole job"
    english = (
        "Hello, this is Dubash again, the AI assistant, and this call is recorded. You offered"
        f" {price} rupees {each}{f' for {wanted}' if job.buys else ''}. "
        + (
            f"{who} is choosing now, and another shop offers {other} rupees{also[0]}."
            " Can you do better?"
            if better
            else f"{who} is choosing now. Can you do a little better than that?"
        )
    )
    buyer = f"{row['user_name']} जी" if known else "मेरे ग्राहक"
    one = per_one(row["item"])[1].replace("के ", "का ")
    what = f"{wanted} के लिए {one}{price} रुपये" if job.buys else f"पूरे काम के {price} रुपये"
    hindi = (
        "नमस्ते जी, मैं AI असिस्टेंट दुभाष फिर से बोल रही हूँ, और यह कॉल रिकॉर्ड हो रही है।"
        f" आपने {what} बताया था। {buyer} अभी चुन रहे हैं"
        + (
            f", और दूसरी दुकान से {other} रुपये का ऑफ़र है{also[1]}। क्या आप इससे कम कर सकते हैं?"
            if better
            else "। क्या आप इसमें थोड़ा और कम कर सकते हैं?"
        )
    )
    return {"English": english, "Hindi": hindi}


def confirmed_offers(db: sqlite3.Connection, task_id: str) -> list[dict[str, Any]]:
    """Each with its terms, what one piece costs in the end, and the needs that it does not meet."""
    limits = load_limits(db, task_id)
    offers, counting = [], talks_that_count(db, task_id)
    for row in db.execute(
        "SELECT offers.*, conversations.contact_id FROM offers"
        " JOIN conversations ON conversations.id = offers.conversation_id"
        " WHERE conversations.task_id = ? AND conversations.kind = 'quote'"
        " AND offers.valid = 1 AND offers.confirmed = 1 AND offers.quantity >= ?"
        " AND offers.delivery_date <= ? AND NOT EXISTS (SELECT 1 FROM left_out WHERE"
        " left_out.task_id = conversations.task_id"
        " AND left_out.contact_id = conversations.contact_id) ORDER BY offers.confirmed_at",
        (task_id, limits.quantity, limits.needed_by.isoformat()),
    ).fetchall():
        if row["conversation_id"] not in counting:
            continue
        terms = load_terms(db, row["conversation_id"])
        offers.append(
            {
                **row,
                "terms": terms,
                "all_in_paise": terms.all_in(row["price_paise"], limits.quantity),
                "problems": terms.problems(limits.needs),
            }
        )
    return offers


def best_offers(db: sqlite3.Connection, task_id: str) -> list[dict[str, Any]]:
    """Offers the user can accept, best first: by the whole cost, then by what comes with it."""
    most = load_limits(db, task_id).max_price_paise
    good = [
        offer
        for offer in confirmed_offers(db, task_id)
        if offer["all_in_paise"] <= most and not offer["problems"]
    ]
    lowest = min((offer["all_in_paise"] for offer in good), default=0)

    def rank(offer: dict[str, Any]) -> tuple[Any, ...]:
        terms: Terms = offer["terms"]
        near = offer["all_in_paise"] <= lowest * NEARLY_THE_SAME
        # A price with a condition, such as half of it in advance, is a little worse too.
        minus = len(terms.drawbacks()) + bool(terms.condition())
        more = (
            (
                minus,
                -(terms.warranty_months or 0),
                not terms.bill,
            )
            if near
            else (0, 0, False)
        )
        # A cost that is still open may grow, so a known one comes first.
        open_cost = terms != Terms() and not terms.cost_is_known
        return (
            not near,
            open_cost,
            *more,
            offer["all_in_paise"],
            offer["delivery_date"],
            offer["confirmed_at"],
        )

    return sorted(good, key=rank)


# "Nahi nahi 630, galat bol diya."
CORRECTS = re.compile(
    r"\W*(?:(?:no|nahi|nahin|नहीं|नही)\W+(?:no|nahi|nahin|नहीं|नही)|sorry|सॉरी|matlab|i mean|मतलब"
    r"|galat|गलत|ग़लत)(?![\w\u0900-\u0963])",
    re.IGNORECASE,
)
FIRST_NO = re.compile(
    r"^\W*(?:(?:ji|arre|bhai|जी|अरे|भाई|sorry|सॉरी)\W+)*(?:(?:no|nahi|nahin|नहीं|नही)(?![\w\u0900-\u0963])\W*)+"
    r"(?=₹|\W*$|(?:matlab|मतलब|sorry|सॉरी)\b)",
    re.IGNORECASE,
)


# "Yes, that is right. But who are you really?" agrees, and then asks about the caller.
ABOUT_THE_CALLER = re.compile(
    r"\b(?:robot|machine|ai|dubash|buyer|record\w*|who are you|real person|kaun|khareeda?r)\b"
    r"|रोबोट|मशीन|दुभाष|ख़रीदार|खरीदार|बायर|रिकॉर्ड|कौन",
    re.IGNORECASE,
)


# "Yes, all correct. I have a customer here, details later." The yes stands.
ONLY_LATER = re.compile(r"\b(?:later|baad mein|baad me)\b|बाद में", re.IGNORECASE)
ABOUT_THE_DEAL = re.compile(
    r"\b(?:price|rate|daam|bhaa?v|final|confirm\w*|order|warranty|delivery|gst|pakka)\b"
    r"|दाम|भाव|क़ीमत|कीमत|रेट|पक्का|ऑर्डर|वारंटी|डिलीवरी|जीएसटी",
    re.IGNORECASE,
)


def _is_side_talk(sentence: str) -> bool:
    if numbers_said(sentence):
        return False
    if ABOUT_THE_CALLER.search(sentence):
        return True
    rest, later = ONLY_LATER.subn("", sentence)
    return bool(later) and not (ABOUT_THE_DEAL.search(rest) or NOT_SURE.search(rest))


def _without_side_talk(words: str) -> str:
    """Only after a clear yes, and only sentences without a number."""
    first, *rest = SENTENCES.findall(words) or [words]
    if not CLEAR_YES.search(first) or first.endswith("?"):
        return words
    return first + "".join(one for one in rest if not _is_side_talk(one))


def _said_yes(words: str) -> bool:
    """At least one sentence is a plain yes, and nothing in the reply takes it back."""
    words = _without_side_talk(words)
    if takes_the_day_back(words):
        return False
    if STARTS_WITH_NO.match(words) or NOT_SURE.search(words):
        return False
    if GO_ON.search(words) and not CLEAR_YES.search(words):
        return False
    # "Yes, that is right, and who is the buyer?" agrees first and then asks something else.
    asks_more = [
        clause
        for sentence in SENTENCES.findall(words)
        if sentence.endswith("?") and not numbers_said(sentence)
        for clause in CLAUSES.findall(sentence)[:-1]
        if CLEAR_YES.search(clause) and len(CLAUSES.findall(sentence)[-1].split()) > 2
    ]
    return any(
        SAID_YES.search(sentence)
        and not sentence.endswith("?")
        and not SAID_NO.search(SAID_FINAL.sub("", sentence))
        for sentence in [*SENTENCES.findall(words), *asks_more]
    )


def agrees(words: str) -> bool:
    """A yes that cannot also hold a new term."""
    return _said_yes(words.replace("’", "'")) and not prices_given(words)


# Speech has no comma: "500 nahi 450 laga lo" and "pehle 500 tha ab 450 kar diya".
WITHOUT_A_COMMA = re.compile(
    r"(₹\d[\d,]*(?:\.\d+)?\s+(?:nahi|nahin|not|नहीं|(?:(?:ka|bola|kaha|का|बोला|कहा)\s+)?(?:tha|thi|था|थी)))"
    r"\s+(?=(?:\S+\s+){0,2}₹\d)",
    re.IGNORECASE,
)


# "480 kar diya aur kam nahi" gives 480.
THEN_NO_LESS = re.compile(
    r"(₹\d[\d,]*(?:\.\d+)?(?:\s+(?!aur\b|isse\b|usse\b|और\b|इससे|उससे|nahi|नहीं)[^\s₹,.]+){1,3})"
    r"\s+(?=(?:aur|isse|usse|और|इससे|उससे)\s+(?:(?:aur|zyada|और)\s+)?(?:kam|neeche|कम|नीचे)\s+(?:nahi|नहीं))",
    re.IGNORECASE,
)


def _amounts(words: str) -> tuple[set[int | None], set[int | None]]:
    """The prices the supplier gave, and the ones it turned down or only repeated."""
    said, refused = set(), set()
    for clause, own in _own_parts(THEN_NO_LESS.sub(r"\1, ", WITHOUT_A_COMMA.sub(r"\1, ", words))):
        amounts = {rupees_to_paise(one or two) for one, two in SAID_PRICE.findall(clause)}
        if not own:
            refused |= amounts
            continue
        if amounts and CORRECTS.match(clause):
            # "650. No no, 630" takes the first price back.
            refused |= said
            said = set()
        # "No, 480 is fixed" turns down Dubash's price and names its own.
        rest = FIRST_NO.sub("", clause)
        turned_down = SAID_NO.search(SAID_FINAL.sub("", rest)) and not FLOOR.search(clause)
        repeats = clause.endswith("?") and not SHALL_I.search(clause)
        no = repeats or turned_down
        (refused if no else said).update(amounts)
    return said, refused


def _own_parts(words: str) -> list[tuple[str, bool]]:
    """Each clause, and whether it can hold the shop's own price."""
    parts = []
    for clause in CLAUSES.findall(words):
        # "I said 480" and "I paid 400" both speak of the shop, and only one is its price.
        pieces = OWN_PART.split(clause) if NOT_THEIRS.search(clause) else [clause]
        for piece in pieces:
            past = IN_THE_PAST.search(piece) and not REPEATS_ITSELF.search(piece)
            parts.append((piece, not NOT_THEIRS.search(piece) and not past))
    return parts


def wants_rival(words: str) -> bool:
    return any(
        WANTS_RIVAL.search(sentence)
        and INVITES.search(sentence)
        and not SAID_PRICE.search(with_digits(sentence))
        and not SAID_NO.search(sentence)
        for sentence in SENTENCES.findall(words)
    )


def loses_patience(words: str, asked_for_less: bool = False, stays: bool = False) -> bool:
    """`stays` is a repeated price. A crowd in the shop counts only next to a no or that."""
    clauses = [clause for clause in CLAUSES.findall(words) if not SENDS_IT.search(clause)]
    if any(LOSES_PATIENCE.search(clause) for clause in clauses):
        return True
    rush = any(IN_A_RUSH.search(one) and not NOT_THE_CALL.search(one) for one in clauses)
    return rush and asked_for_less and (stays or bool(SAID_NO.search(words)))


def prices_given(words: str) -> set[int | None]:
    """The prices in the supplier's words that it really offered."""
    return _amounts(with_rupees(words))[0]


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


def _calls_it_final(words: str) -> bool:
    floor = any(FLOOR.search(clause) and _amounts(clause)[0] for clause in CLAUSES.findall(words))
    return floor or bool(CALLS_IT_FINAL.search(words))


def rivals_told(offered: list[int], dubash: list[str]) -> list[int]:
    """The real offers that Dubash really spoke about. The desk can only ask it to."""
    spoken: set[int | None] = set()
    for text in dubash:
        if OTHER_OFFER.search(text):
            found = SAID_PRICE.findall(with_digits(text))
            spoken |= {rupees_to_paise(one or two) for one, two in found}
    return [price for price in dict.fromkeys(offered) if price in spoken]


# "I have only half of what you want". Not "half an hour" and not "half the price".
HALF = re.compile(
    r"\bhalf (?:of )?(?:what|that|this|it|them|the (?:order|quantity|pieces|stock|number))\b"
    r"|\b(?:only|just) half\b(?! an?\b)|\baadh[ae] (?:hi|pieces?|maal|stock)\b"
    r"|आधे? (?:ही|पीस|माल|स्टॉक|हैं)|आधा (?:ही|माल|स्टॉक)|अर्धे",
    re.IGNORECASE,
)


def _can_do_all(words: str, quantity: int) -> bool:
    """ "25 pieces का order ठीक है", also if the agent did not send the 25."""
    # "Yes, with fifty percent advance" is about no 50 pieces.
    words = SHARE.sub(" ", with_digits(words))
    return quantity > 1 and any(
        quantity in numbers_said(clause)
        and not clause.endswith("?")
        and not SAID_NO.search(clause)
        and not NOT_SURE.search(clause)
        for clause in CLAUSES.findall(words)
    )


def _turned_down(words: str, day: date) -> bool:
    """ "Not by 1 January" names a day, but does not offer it."""
    return any(
        day_named(clause, india_today()) == day and (clause.endswith("?") or SAID_NO.search(clause))
        for clause in CLAUSES.findall(words)
    )


# "Baaki kal baat karenge", "aaj hi phone se part bhejo", "send me the money today".
NO_DELIVERY = re.compile(
    r"बात कर|बात हो|देखेंगे|देखूँग|देखूंग|डिटेल|पैसे|पैसा|पेमेंट|एडवांस|हिस्सा|आधा|भिजवा|ट्रांसफर|स्टॉक|बता"
    r"|(?:ऑर्डर|order) (?:दे|दो|कर|भेज|de\b|do\b|kar|bhej)"
    r"|\b(?:baat|talk|discuss|details?|dekhenge|dekhte|pais[ae]|money|payment|pay|paid|advance|part"
    r"|half|aadha|hissa|transfer|upi|phone ?pe|gpay|paytm|phone|call|stock|tell me|let me know"
    r"|batao?|bata do|place the order|give the order|order now)\b",
    re.IGNORECASE,
)
WE_BRING_IT = re.compile(
    r"\bdeliver\w*|\b(?:mil jay\w*|bhej (?:d[ue]\w*ng\w*)|pah?un?ch\w*|you.?ll get"
    r"|will (?:get|send|reach))\b"
    r"|डिलीवर|डिलिवर|मिल जा|पहुँच|पहुंच|(?:भेज|दे) (?:दूँग|दूंग|देंग|पाऊ|सक)|भिजवा (?:दूँग|दूंग|देंग)"
    r"|(?<![\u0900-\u0963])माल |सामान",
    re.IGNORECASE,
)


def _for_the_day(words: str) -> str:
    """The words that can hold a delivery day. Days about money, talk and the rate are gone."""
    return "".join(
        clause
        for clause in CLAUSES.findall(_without_rate_deadline(words))
        if WE_BRING_IT.search(clause) or not NO_DELIVERY.search(clause)
    )


# "Yes, all right. But the 1st is difficult."
_THE_DAY = (
    r"(?:तारीख|दिसंबर|जनवरी|डेट|(?<![\u0900-\u0963])(?:तक|दिन|कल|परसों)(?![\u0900-\u0963])|(?:सोम|मंगल|बुध|गुरु|शुक्र|शनि|रवि)वार"
    r"|\b(?:ta+r[ie]+kh|december|january|date|day|tak|kal|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b"
    r"|\bby (?:then|that|the \d|\d))"
)
_CANNOT = (
    r"(?:गलत|ग़लत|मुश्किल|नामुमकिन|नहीं (?:हो|भेज|पहुँच|पहुंच|दे|कर|मिल|आ)"
    r"|(?:भेज|पहुँचा|पहुंचा|दे|हो|कर) नहीं"
    r"|\b(?:galat|mushkil|wrong|incorrect|difficult|hard"
    r"|not (?:right|possible|sure|correct)|impossible"
    r"|can.?t|cannot|won.?t|nahi\w* (?:ho|bhej|de|kar|mil)\w*)\b)"
)
DAY_TAKEN_BACK = re.compile(rf"{_THE_DAY}.*{_CANNOT}|{_CANNOT}.*{_THE_DAY}", re.IGNORECASE)
STILL_STANDS = re.compile(
    r"(?:गलत|मुश्किल|दिक्कत|problem) (?:बात )?(?:नहीं|नही)|\bnot (?:wrong|difficult|hard)"
    r"|\bno (?:problem|difficulty)"
    r"|जल्दी|पहले|\b(?:earlier|sooner|before|jaldi|pehle|free|cost|charge\w*|extra)\b|फ्री|फ़्री|मुफ़्त|मुफ्त|शुल्क"
    r"|अभी तक|इतने|₹|\d{3,}|\b(?:abhi tak|itne)\b|दाम|भाव|रेट|\b(?:price|rate|less|kam)\b"
    r"|(?<![\u0900-\u0963])कम(?![\u0900-\u0963])|वापस|return",
    re.IGNORECASE,
)


def takes_the_day_back(words: str) -> bool:
    return any(
        DAY_TAKEN_BACK.search(clause) and not STILL_STANDS.search(clause) and "?" not in clause
        for clause in CLAUSES.findall(with_digits(words))
    )


def _still_names_a_day(words: str, day: date | None) -> bool:
    """ "The 31st is wrong, the 2nd of January is right." """
    rest = "".join(one for one in CLAUSES.findall(words) if not takes_the_day_back(one))
    if day and re.search(rf"(?<!\d){day.day}(?!\d)", rest):
        return True
    return bool(rest.strip()) and _names_a_day(rest)


GETS_IT = re.compile(
    r"\b(?:deliver\w*|you.?ll get|will get|mil jay\w*|bhej d\w*|send)\b|डिलीवर|मिल जा"
    r"|भेज|मिळ|पोहोच|पाठव",
    re.IGNORECASE,
)


NOT_THE_GOODS = re.compile(
    r"\b(?:confirm\w*|call|phone|ask|pay\w*|batat?\w*|pooch\w*)\b|कन्फ़?र्म|कॉल|फ़ोन|फोन|पूछ|बता",
    re.IGNORECASE,
)


def _about_the_goods(words: str) -> str:
    """ "I will confirm the order tomorrow" is no delivery day."""
    return " ".join(
        sentence
        for sentence in SENTENCES.findall(words)
        if GETS_IT.search(sentence) or not NOT_THE_GOODS.search(sentence)
    )


def _tomorrow(words: str) -> date | None:
    """ "उद्या" in an offer. "Open today" and "today's price" are no delivery day."""
    words = _about_the_goods(words)
    day = day_relative(words, india_today())
    return day if day and day > india_today() and not CLOSED.search(words) else None


def _is_for_each(words: str) -> bool:
    """Whether a price "for all" is the price of each, as in "₹400 सब का एक ही rate"."""
    for found in ALL_COST.finditer(words):
        # What is said near this number: up to the next number, or the end of the sentence.
        before = re.split(r"\d|[.।!?]", words[: found.start()])[-1]
        after = re.split(r"\d|[.।!?]", words[found.end() :])[0]
        if SAME_FOR_EACH.search(before) or SAME_FOR_EACH.search(after):
            return True
    return bool(FOR_ALL_KINDS.search(words))


def _share_of_total(total: int, quantity: int, near: int) -> int | None:
    """One piece of a price for all, or None if the number may just as well be for one."""
    share, rest = divmod(total, quantity)
    if rest or not share or share % 100:
        return None
    # ₹600 "for all 60" is ₹10 each. If that is far from the going price, Dubash asks.
    closer = abs(math.log(share / near)) < abs(math.log(total / near))
    return share if closer and near / 5 <= share <= near * 5 else None


def _names_a_day(words: str | None) -> bool:
    """Whether code can read a day in the words, or cannot read the words at all."""
    if not words or not readable_script(words):
        return True
    today, words = india_today(), _for_the_day(words)
    return any(read(words, today) for read in (day_named, weekday_named, day_relative, day_within))


def _day_is_open(earlier: Iterable[str], words: str | None) -> bool:
    """Whether they spoke of a wait of "some days" and have named no day since."""
    is_open = False
    for one in (*earlier, words or ""):
        if IN_SO_MANY_DAYS.search(one) or (one and _names_a_day(one)):
            is_open = False
        elif VAGUE_WAIT.search(one):
            is_open = True
    return is_open


def _is_like(paise: int, near: int | None) -> bool:
    """Whether it could be the price, if one costs about `near`."""
    return bool(near) and 0.6 <= paise / near <= 1.6


def _is_total(total: int, one: int, quantity: int) -> bool:
    return quantity > 1 and abs(one * quantity - total) <= total * 0.02


def _only_what_was_said(
    heard: Offer,
    words: str | None,
    limits: Limits,
    day_asked: bool = True,
    near: int | None = None,
    by_the_dozen: bool = False,
    only_a_guess: bool = False,
) -> Offer:
    """Check the agent's claims against the supplier's own words.

    `near` is about what one costs: this shop's earlier price, or the usual one, which is
    `only_a_guess`.
    """
    if words is None:
        return replace(heard, confirmed=False, final=False)
    # "Ek dozen 5160" is 430 for one, and "2 dozen" are 24 pieces.
    of_a_dozen = one_of_a_dozen(words) if limits.quantity > 1 else None
    beside = {rupees_to_paise(one) for one in (*charges(with_digits(words)), *advances(words))}
    spoken, words = words, with_rupees(pieces_in_dozens(words), limits.quantity)
    said, refused = _amounts(words)
    # "108 lena padega" is how many they sell, and not what one costs.
    least = conditions_said(spoken, limits.quantity).get("least") if limits.quantity > 1 else None
    if least and not _is_like(least * 100, near):
        said = said - {least * 100}
        if heard.price_paise == least * 100:
            heard = replace(heard, price_paise=None)
    if heard.quantity is not None and heard.quantity < limits.quantity:
        counted = heard.quantity in numbers_said(words) or COUNT_IN_WORDS.search(words)
        if not counted or (heard.quantity == 1 and not ONLY_ONE.search(words)):
            # The agent took "720 for one", or a price alone, as an offer of that many pieces.
            heard = replace(heard, quantity=None)
    if HALF.search(words) and limits.quantity > 1 and not numbers_said(words) & {heard.quantity}:
        heard = replace(heard, quantity=limits.quantity // 2)
    if heard.quantity is None and _can_do_all(words, limits.quantity):
        heard = replace(heard, quantity=limits.quantity)
    price, day = heard.price_paise, heard.delivery_date
    all_words, words = words, _for_the_day(words)
    if day is None and GETS_IT.search(words):
        day = _tomorrow(words)
    named = day_named(words, india_today()) or (
        None if weekday_named(words, india_today()) else _tomorrow(words)
    )
    if (
        day
        and not named
        and not weekday_named(words, india_today())
        and not re.search(rf"(?<!\d){day.day}(?!\d)", words)
        and (
            (VAGUE_WAIT.search(words) and not IN_SO_MANY_DAYS.search(words))
            or not (ABOUT_A_DAY.search(_about_the_goods(words)) or (day_asked and _said_yes(words)))
        )
    ):
        # The agent filled in a date. The supplier has not said one.
        day = None
    elif day and named and named != day and not _turned_down(words, named):
        # "1 January" was once saved as 1 December.
        day = named
    elif day and not (SAID_NO.search(words) or CLOSED.search(words) or "?" in words):
        # "I can come on Sunday" is Sunday, even if the agent sent the last day that suits the user.
        day = day_said(words, india_today(), day)
    words = all_words
    known = None if only_a_guess else near
    was_cut, after_cut, no_prices = cut_from(words, known)
    said -= no_prices
    if price in no_prices:
        price = None
    if price and known and not said and price >= known * 5 and limits.quantity > 1:
        price = None  # "1 lakh ka maal hai" is no price of one.
    for_each = _is_for_each(words)
    total_said = bool(FOR_ALL.search(words)) and not FOR_ONE.search(words) and not for_each
    totals = {rupees_to_paise(one.replace(",", "")) for one in ALL_COST.findall(words)}
    totals = set() if for_each else totals - {0}
    near = near or limits.max_price_paise
    of_all = {
        one for one in said for total in said if one and _is_total(total, one, limits.quantity)
    }
    fits_order, for_so_many = price_for(words, limits.quantity, near)
    if apart := gst_apart(words):
        # "440 hai, GST ke saath 519" is 440 and GST on top.
        price = apart[0]
    elif of_a_dozen:
        # "430 each, 5160 a dozen" names the price of one too.
        price = next((one for one in said if one and abs(one - of_a_dozen) <= 100), of_a_dozen)
    elif len(of_all) == 1:
        price = of_all.pop()  # "44 thousand for the full lot, 440 each".
    elif len(totals) == 1 and limits.quantity > 1:
        price = _share_of_total(totals.pop(), limits.quantity, near)
    elif price is not None and total_said and price * limits.quantity in said:
        # "36,000 for all of them" was divided correctly by the agent.
        pass
    elif total_said and known and len(said) == 1 and _is_like(max(said) // limits.quantity, known):
        price = round(max(said) / limits.quantity)  # "22000 total hoga"
    elif said and total_said:
        # A total is not the price of one piece, so Dubash asks for that.
        price = None
    elif for_each and said and near and min(said) > near * 5:
        # "38,000, the same for all" is no price of one ₹400 blanket.
        price = None
    elif fits_order and limits.quantity > 1:
        # "50 pe 450, 100 pe 420" names two prices, and only one is for this order.
        price = for_so_many
    elif (cut := after_discount(words)) and near / 5 <= cut <= near * 5:
        price = cut
    elif was_cut and after_cut:
        price = after_cut  # "20 rupees less"
    elif len(said) == 1:
        price = said.pop()
        if price >= near * 1.9 and limits.quantity > 1 and not FOR_ONE.search(words):
            # "44 thousand last", after 450 for one, does not say "total".
            if _is_like(price // limits.quantity, near):
                price = round(price / limits.quantity)
            elif price >= near * 5 and limits.quantity in numbers_said(words):
                price = _share_of_total(price, limits.quantity, near) or price
        if by_the_dozen and near and abs(math.log(price / 12 / near)) < abs(math.log(price / near)):
            price = round(price / 12)  # "5160 last", after "a dozen is 5400".
    elif price is not None and not said and price in beside:
        # "Yes, but 500 for the ladder" is no price of 500.
        price = None
    elif price in refused - said:
        # "650 is not possible" is not an offer of 650.
        price = None
    return replace(
        heard,
        price_paise=price,
        delivery_date=day,
        confirmed=heard.confirmed and _said_yes(words),
        final=(heard.final and _calls_it_final(words))
        or (price is not None and _named_last_price(words, price)),
    )


def _save(
    db: sqlite3.Connection,
    conversation_id: str,
    heard: Offer,
    original_words: str | None,
    new_terms: bool = False,
    day_is_open: bool = False,
) -> tuple[str, Offer]:
    """Save the offer, and return it as the desk understands it.

    An offer counts as confirmed only if Dubash was told to repeat these same terms, so
    the agent cannot skip repeating them back. New terms replace the older offer.
    With `new_terms`, the yes came with a cost or a condition that was not repeated yet.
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
            delivery_date=heard.delivery_date or (None if day_is_open else known),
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
            and not new_terms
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


def _reasons(
    limits: Limits, job: Job, can_offer: list[str], pushes: tuple[str, ...]
) -> Reason | None:
    """Only true ones, and each is said once: the two strongest at first, the rest at the end."""
    reasons = true_reasons(job, limits.quantity, can_offer)
    left = reasons[REASONS_AT_FIRST:] if pushes else reasons[:REASONS_AT_FIRST]
    return together(left) if left else None


def _ask_lower(last: bool, reason: Reason | None, job: Job) -> tuple[str, str, str]:
    """What to do, and then the whole Hindi and English line."""
    because = f", {reason.english}" if reason else ""
    calm = " Do not thank them for the price, repeat it back or accept it."
    if last:
        return (
            f"Answer in a few words what they just said. Then ask kindly what their very last price"
            f" is for this {'order' if job.buys else 'job'}{because}." + calm,
            (f"{reason.hindi} " if reason else "जी, ") + job.last_price_in_hindi,
            lines.last_price(reason, job),
        )
    return (
        f"Bargain. Ask what better price they could do{because}. Name no price yourself, and"
        " do not say that their price is high." + calm,
        *reversed(lines.open_request(reason)),
    )


def _order(offer: Offer, item: str, terms: Terms, job: Job) -> str:
    return order_in_words(offer.price_paise, offer.quantity, offer.delivery_date, item, terms, job)


def order_in_words(
    price_paise: int, quantity: int, day: date, item: str, terms: Terms, job: Job
) -> str:
    order = job.repeat.format(
        price=format_rupees(price_paise), wanted=count_of(quantity, item), day=spoken_date(day)
    )
    extras = terms.in_words()
    return f"{order}, {extras}" if extras else order


def _wording(
    move: Move,
    limits: Limits,
    offer: Offer,
    item: str,
    terms: Terms,
    job: Job,
    rival: int | None,
    rival_terms: str = "",
    because: str = "",
) -> str:
    """What the agent is told. It must never hint at the user's limit."""
    if move is Move.ASK_MISSING:
        missing = [
            name
            for name, value in (
                (f"what {job.price_name} is", offer.price_paise),
                (f"if they can supply all {job.count(limits.quantity)[0]}", offer.quantity),
                (job.ask_day, offer.delivery_date),
            )
            if value is None
        ]
        return f"Ask politely {' and '.join(missing)}." + STAY_OPEN
    if move is Move.ASK_DETAILS:
        asks = list(questions(terms, limits.needs, job.buys).values())
        return (
            f"In one short question, ask {' and '.join(asks)}. When they answer, call record_offer"
            " with what they said." + STAY_OPEN
        )
    if move is Move.REPEAT_BACK:
        order = _order(offer, item, terms, job)
        return (
            f"Repeat this back and ask if it is right: {order}."
            " They must clearly say yes. When they answer, call record_offer again."
        )
    if move is Move.ASK_TERMS:
        can_do = job.can_do.format(
            quantity=job.count(limits.quantity)[0], day=spoken_date(limits.needed_by)
        )
        return f"Ask politely if they {can_do}. Do not talk about the price now." + STAY_OPEN
    if move is Move.MENTION_RIVAL:
        return (
            f"There is another offer at {format_rupees(rival)} rupees {job.each}{rival_terms}."
            f" Ask kindly if they can do better{because}. Do not say who made it, and do not thank"
            " them for the price."
        )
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


def _details_in_hindi(terms: Terms, limits: Limits, goods: bool) -> str:
    asks = questions(terms, limits.needs, goods)
    parts = []
    if "gst" in asks and "delivery" in asks:
        parts.append("इसमें जीएसटी और डिलीवरी शामिल है")
    elif "gst" in asks:
        parts.append("इसमें जीएसटी शामिल है")
    elif terms.delivery == "extra" and "delivery" in asks:
        parts.append("डिलीवरी का कितना लगेगा")
    elif "delivery" in asks:
        parts.append("इसमें डिलीवरी शामिल है")
    parts += [
        words
        for topic, words in (
            ("bill", "जीएसटी बिल मिलेगा"),
            ("warranty", "वारंटी कितनी है"),
            ("brand", "कौन सा ब्रांड है"),
        )
        if topic in asks
    ]
    return f"जी, {', और '.join(parts)}?"


def _details_in_english(terms: Terms, limits: Limits, goods: bool) -> str:
    asks = questions(terms, limits.needs, goods)
    parts = []
    if "gst" in asks and "delivery" in asks and terms.delivery != "extra":
        parts.append("are GST and delivery included in that")
    else:
        if "gst" in asks:
            parts.append("is GST included in that")
        if "delivery" in asks:
            extra = terms.delivery == "extra"
            parts.append("how much is the delivery" if extra else "is delivery included")
    parts += [
        words
        for topic, words in (
            ("bill", "do you give a GST bill"),
            ("warranty", "how long is the warranty"),
            ("brand", "which brand is it"),
        )
        if topic in asks
    ]
    joined = ", ".join(parts[:-1]) + ", and " + parts[-1] if len(parts) > 1 else parts[0]
    return f"All right, {joined}?"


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
        detail_asks=db.execute(
            "SELECT COUNT(*) FROM desk_moves WHERE conversation_id = ? AND move = 'ASK_DETAILS'",
            (conversation["id"],),
        ).fetchone()[0],
        lowest_rival_told=conversation["lowest_rival_told"],
        pushes=tuple(ask["move"] for ask in asks),
        impatient=conversation["impatient_after"] is not None,
        asks_since_impatient=conversation["price_asks"] - (conversation["impatient_after"] or 0),
    )
    return talk, same_round


def _just_did(db: sqlite3.Connection, conversation: sqlite3.Row, move: Move) -> bool:
    """The agent saved the same sentence twice. They have not answered this move yet."""
    last = db.execute(
        "SELECT move, created_at FROM desk_moves WHERE conversation_id = ?"
        " ORDER BY rowid DESC LIMIT 1",
        (conversation["id"],),
    ).fetchone()
    return (
        conversation["session_type"] == "voice"
        and last is not None
        and last["move"] == move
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


def _asked_now(
    db: sqlite3.Connection, conversation: sqlite3.Row, needs: Needs, job: Job
) -> set[str]:
    """The topics of Dubash's last question, so that a plain "yes" can answer them."""
    last = db.execute(
        "SELECT move FROM desk_moves WHERE conversation_id = ? ORDER BY rowid DESC LIMIT 1",
        (conversation["id"],),
    ).fetchone()
    if last is None or last["move"] != Move.ASK_DETAILS:
        return set()
    return set(questions(load_terms(db, conversation["id"]), needs, job.buys))


def _prices_named(db: sqlite3.Connection, conversation: sqlite3.Row) -> set[int | None]:
    """What Dubash itself named, so that "yes" can mean it. The model once divided 6,300 by six."""
    return {conversation["lowest_rival_told"], conversation["unclear_price_paise"]}


# "This rate is only till tomorrow evening" says how long the offer lasts, and no delivery day.
_RATE = r"(?:rate|price|offer|deal|quote|bhaa?[vw]|daam|रेट|भाव|दाम|कीमत|क़ीमत|ऑफ़र|ऑफर|डील)"
_NOT_SENT = r"(?!deliver|send|reach|डिलीवर|डिलिवर|भेज|पहुँच|पहुंच|मिल)"
RATE_LASTS = re.compile(
    rf"\b{_RATE}\b(?:{_NOT_SENT}[^.।?!])*"
    r"\b(?:expir\w*|valid|ends?|lasts|clos(?:e|es|ing)"
    r"|only (?:for )?(?:today|by|on|till|until))\b"
    # "My rate is 2020, all 5 till Thursday" names the day of the goods.
    rf"|\b{_RATE}\b(?:{_NOT_SENT}(?!\ball\b|\d+ (?:pieces?|pcs|units?)\b)[^.।?!])*"
    r"\b(?:till|until)\b"
    # "Lock it in by tonight." "Friday तक order पक्का करो।"
    r"|\b(?:lock|grab|decide|finali[sz]e|book|confirm (?:it|the|your|this|by|before))\b"
    r"[^.।?!]*\b(?:by|before|till|until)\b"
    r"|(?:तक|tak)\b[^.।?!]*(?:फ़ैसला|फैसला|(?:पक्का|बुक|कन्फ़र्म|कन्फर्म|फ़ाइनल|फाइनल|confirm|book|final) "
    r"(?:कर(?![\u0900-\u0963]*ूँ?ग| द[ूे][ँं]?[गं])|kar\b(?! d)|karo\b|karna\b))"
    rf"|(?:तक|tak)\s+(?:(?:ही|hi|तो|to)\s+)?(?:यह|ये|yeh?|इस|is)?\s*{_RATE}\s+"
    r"(?:ही\s+|hi\s+)?(?:है|hai|मिल|mil|रहेगा|rahega|चलेगा|chalega)"
    r"|\b(?:expir\w*|valid (?:till|until|for))\b"
    rf"|(?<![\w\u0900-\u0963]){_RATE}(?![\w\u0900-\u0963])"
    rf"(?:\s+{_NOT_SENT}(?!₹|\d{{3}})[^\s,]+){{0,5}}?\s+(?:तक|tak)"
    r"(?:\s+(?:ही|hi|का|ka))?(?:\s+(?:है|hai|रहेगा|rahega|मिलेगा|milega|चलेगा|chalega|valid))?"
    r"\s*[.।,!]?\s*$",
    re.IGNORECASE,
)


def _without_rate_deadline(words: str) -> str:
    kept = []
    for sentence in SENTENCES.findall(words):
        if not RATE_LASTS.search(sentence):
            kept.append(sentence)
        elif GETS_IT.search(sentence):
            kept += [one for one in CLAUSES.findall(sentence) if not RATE_LASTS.search(one)]
    return "".join(kept)


def _from_nowhere(
    db: sqlite3.Connection, conversation: sqlite3.Row, heard: Offer, words: str | None
) -> bool:
    """The agent once asked about 2,500 after "the warranty is one year". The price was 2,050."""
    if not words or not readable_script(words) or max(numbers_said(words), default=0) >= 100:
        return False
    # Only the latest price. "Delivery is 9% extra" once brought an old, higher one back.
    known = {
        row["price_paise"]
        for row in db.execute(
            "SELECT price_paise FROM offers WHERE conversation_id = ? AND valid = 1",
            (conversation["id"],),
        )
    } - {None}
    if _said_yes(words) and not known:
        return False
    if _said_yes(words) and heard.price_paise in _prices_named(db, conversation):
        return False
    return bool(known) and heard.price_paise not in known and not any(prices_given(words))


def readable_script(words: str) -> bool:
    """Code reads number words in Hindi, Marathi and English only."""
    return not re.search(r"[\u0980-\u0d7f]", words)


def _unclear_price(
    db: sqlite3.Connection,
    conversation: sqlite3.Row,
    heard: Offer,
    words: str | None,
    limits: Limits,
    job: Job,
) -> DeskReply | None:
    """A price that code cannot find in the words is a guess, so Dubash asks before it counts."""
    price, before = heard.price_paise, conversation["unclear_price_paise"]
    if price is None or not words:
        return None
    known = {
        row["price_paise"]
        for row in db.execute(
            "SELECT price_paise FROM offers WHERE conversation_id = ?", (conversation["id"],)
        )
    }
    readable = _amounts(with_rupees(words, limits.quantity))
    if price in known or any(readable) or price / 100 in numbers_said(words):
        return None
    if before == price or _said_yes(words):
        return None  # They were asked about exactly this price, and it was not another one.
    return _ask_about(db, conversation, price, job)


def _too_far(
    db: sqlite3.Connection,
    conversation: sqlite3.Row,
    heard: Offer,
    words: str | None,
    saved: int | None,
    job: Job,
) -> DeskReply | Offer:
    """After 500, the 20 in "20 rupaye zyada lagenge" is no price. Dubash asks before it counts."""
    price = heard.price_paise
    if not (price and saved and words) or saved <= price * 2 <= saved * 4:
        return heard
    if conversation["unclear_price_paise"] != price:
        return _ask_about(db, conversation, price, job)
    # They were just asked about this number.
    return heard if _said_yes(words) else replace(heard, price_paise=None)


def _ask_about(
    db: sqlite3.Connection, conversation: sqlite3.Row, price: int, job: Job
) -> DeskReply:
    db.execute(
        "UPDATE conversations SET unclear_price_paise = ? WHERE id = ?",
        (price, conversation["id"]),
    )
    amount = format_rupees(price)
    return DeskReply(
        Move.ASK_MISSING,
        f"You may have misheard the price. Ask only if they mean {amount} rupees {job.each}. When"
        " they answer, call record_offer again with the price that they say." + STAY_OPEN,
        None,
        f"जी, मैं ठीक से समझ लूँ, {amount} रुपये कहा आपने?",
        f"Sorry, let me get this right. Did you say {amount} rupees?",
    )


def record_offer(
    db: sqlite3.Connection,
    conversation: sqlite3.Row,
    heard: Offer,
    original_words: str | None = None,
    heard_terms: Terms | None = None,
    earlier: Iterable[str] = (),
) -> DeskReply:
    """`earlier` is what they said before, such as "the rate is fixed, tell me".

    Call inside a transaction, so two suppliers cannot change the picture midway."""
    task = db.execute("SELECT * FROM tasks WHERE id = ?", (conversation["task_id"],)).fetchone()
    limits, job = load_limits(db, task["id"]), job_of(db, task["id"])
    # Under 100, a bare number such as "89 ही है" is a price only next to an earlier price.
    known = db.execute(
        "SELECT COALESCE((SELECT price_paise FROM offers WHERE conversation_id = ? AND valid = 1"
        " AND price_paise > 0), (SELECT usual_price_paise FROM tasks WHERE id = ?)) AS near",
        (conversation["id"], conversation["task_id"]),
    ).fetchone()
    read = original_words
    if original_words and not prices_given(original_words):
        near = known["near"] and known["near"] / 100
        read = mark_small_prices(original_words, near, limits.quantity)
    if heard.price_paise is not None and _from_nowhere(db, conversation, heard, read):
        heard = replace(heard, price_paise=None)
    before = db.execute(
        "SELECT MAX(price_paise) AS price, EXISTS (SELECT 1 FROM desk_moves WHERE conversation_id"
        " = ? AND move IN ('ASK_LOWER', 'MENTION_RIVAL')) AS asked FROM offers"
        " WHERE conversation_id = ? AND valid = 1",
        (conversation["id"], conversation["id"]),
    ).fetchone()
    stays = bool(before["price"]) and before["price"] in prices_given(read or "")
    if conversation["impatient_after"] is None and (
        loses_patience(original_words or "", bool(before["asked"]), stays)
        or any(loses_patience(words) for words in earlier)
    ):
        db.execute(
            "UPDATE conversations SET impatient_after = price_asks WHERE id = ?",
            (conversation["id"],),
        )
        conversation = db.execute(
            "SELECT * FROM conversations WHERE id = ?", (conversation["id"],)
        ).fetchone()
    if (
        heard.price_paise
        and heard.price_paise != before["price"]
        and before["price"]
        and before["price"] / 100 in numbers_said(original_words or "")
        and not (prices_given(read or "") - {before["price"]})
    ):
        # "5100 is final, not one rupee less" names no other price.
        heard = replace(heard, price_paise=before["price"])
    if unclear := _unclear_price(db, conversation, heard, read, limits, job):
        return unclear
    if not job.buys:
        heard = replace(heard, quantity=limits.quantity)
    last = db.execute(
        "SELECT move FROM desk_moves WHERE conversation_id = ? ORDER BY rowid DESC LIMIT 1",
        (conversation["id"],),
    ).fetchone()
    # "Yes" to a question about GST or the price agrees to no day.
    # In a second call the day of the first one stands too.
    has_day = db.execute(
        "SELECT 1 FROM offers WHERE conversation_id = ? AND valid = 1 AND delivery_date > ''",
        (conversation["id"],),
    ).fetchone()
    day_asked = last is None and not has_day
    if last is not None:
        day_asked = last["move"] not in (
            Move.ASK_DETAILS,
            Move.ASK_LOWER,
            Move.MENTION_RIVAL,
            Move.REPEAT_BACK,  # A yes keeps the day that was repeated.
        )
    saved = db.execute(
        "SELECT MAX(price_paise) AS price FROM offers WHERE conversation_id = ? AND valid = 1",
        (conversation["id"],),
    ).fetchone()
    by_the_dozen = any(one_of_a_dozen(words) for words in earlier)
    heard = _only_what_was_said(
        heard,
        read,
        limits,
        day_asked,
        known["near"],
        by_the_dozen,
        only_a_guess=not saved["price"],
    )
    asks_count = last is not None and last["move"] in (Move.ASK_MISSING, Move.ASK_TERMS)
    if asks_count and saved["price"] and heard.price_paise and job.buys:
        count = heard.price_paise // 100
        if count * 100 == heard.price_paise and heard.price_paise < saved["price"] * 0.4:
            # "हाँ 50 मिलेगा" answers "can you give all 20?".
            heard = replace(heard, price_paise=None, quantity=count)
    if has_day and last is not None and not day_asked and heard.delivery_date:
        if not _names_a_day(original_words):
            # The agent filled in the user's own day beside a plain yes.
            heard = replace(heard, delivery_date=None)
    if heard.delivery_date and _day_is_open(earlier, original_words):
        # "It takes some days", and then "yes, all 30": that yes is about the pieces.
        whole_order = db.execute(
            "SELECT 1 FROM offers WHERE conversation_id = ? AND valid = 1 AND quantity >= ?",
            (conversation["id"], limits.quantity),
        ).fetchone()
        only_the_day = asks_count and whole_order and not VAGUE_WAIT.search(original_words or "")
        if not (only_the_day and _said_yes(original_words or "")):
            heard = replace(heard, delivery_date=None)
    if original_words and takes_the_day_back(original_words):
        if not _still_names_a_day(original_words, heard.delivery_date):
            heard = replace(heard, delivery_date=None)
    if original_words and heard.price_paise:
        spoken = with_rupees(read, limits.quantity)
        with_tax = gst_apart(spoken, saved["price"])
        if with_tax and with_tax[0] != heard.price_paise:
            heard = replace(heard, price_paise=with_tax[0])
    else:
        with_tax = None
    checked = _too_far(db, conversation, heard, original_words, saved["price"], job)
    if isinstance(checked, DeskReply):
        return checked
    heard = checked
    if heard.quantity is not None and heard.quantity > limits.quantity:
        # "I have 200" means enough for this order. The repeat asks about the order itself.
        heard = replace(heard, quantity=limits.quantity)
    asked = _asked_now(db, conversation, limits.needs, job)
    if original_words and GO_ON.search(original_words) and not CLEAR_YES.search(original_words):
        asked = set()  # "Yes, tell me" says nothing about GST or a bill.
    if original_words and ONLY_A_SLIP.search(original_words):
        if load_terms(db, conversation["id"]).gst is None:
            asked |= {"gst"}  # A shop that gives only a slip puts no tax on top.
    if "delivery" in asked and load_terms(db, conversation["id"]).delivery == "extra":
        asked -= {"delivery"}  # "How much is the delivery?" has no yes.
    before = load_terms(db, conversation["id"])
    told = only_what_was_said(heard_terms or Terms(), original_words, asked)
    if original_words:
        if REST_INCLUDED.search(original_words):
            for cost in ("gst", "delivery"):
                named = re.search(TOPICS[cost], original_words, re.IGNORECASE)
                if getattr(before, cost) == "extra" and not named:
                    told = replace(told, **{cost: None})
        if with_tax:
            told = replace(told, gst="extra", gst_percent=with_tax[1])
        told = replace(told, **conditions_said(original_words, limits.quantity))
        if told.least and heard.price_paise == told.least * 100:
            told = replace(told, least=None)  # The number is the price.
        if (
            before.least
            and not told.least
            and (_said_yes(original_words) or _can_do_all(original_words, limits.quantity))
        ):
            told = replace(told, least=0)
    terms = add_terms(db, conversation["id"], told)
    new_terms = terms.asks_more_than(before)
    if new_terms:
        heard = replace(heard, confirmed=False)
    offer_id, offer = _save(
        db,
        conversation["id"],
        heard,
        original_words,
        new_terms,
        takes_the_day_back(original_words or ""),
    )
    offer = replace(
        offer,
        all_in_paise=offer.price_paise and terms.all_in(offer.price_paise, limits.quantity),
        lacks_need=bool(terms.problems(limits.needs)),
        least=terms.least or 0,
        least_is_open=bool(terms.least)
        and not told.least
        and not SAID_NO.search(original_words or ""),
        open_questions=len(asks := questions(terms, limits.needs, job.buys)),
        cost_is_open=bool(asks.keys() & {"gst", "delivery"}),
    )
    talk, same_round = _talk_so_far(db, conversation, offer)
    talk = replace(talk, wants_rival=wants_rival(original_words or ""))
    found = best_rival(db, task["id"], conversation["contact_id"], limits, terms, offer.price_paise)
    rival = found and found[0]
    rival_terms = lines.rival_terms(found[1], terms) if found else ("", "")

    def reply(move: Move, pushes: tuple[str, ...] = talk.pushes) -> DeskReply:
        told = rival if move is Move.MENTION_RIVAL else None
        reason = _reasons(limits, job, json.loads(task["can_offer"]), pushes)
        if move is Move.ASK_LOWER:
            last = asks_for_last_price(pushes, talk.impatient)
            say, hindi, english = _ask_lower(last, reason, job)
            return DeskReply(move, say, None, hindi, english)
        hindi = english = None
        if move is Move.MENTION_RIVAL:
            english, hindi = lines.rival(
                rival, job, limits.quantity, rival_terms, None if pushes else reason
            )
        elif move is Move.ASK_MISSING:
            count = limits.quantity if offer.quantity is None else None
            english, hindi = lines.missing(
                offer.price_paise is None,
                count,
                offer.delivery_date is None,
                job,
                pick_up=terms.delivery == "none",
            )
        elif move is Move.ASK_TERMS and terms.least:
            english, hindi = lines.fewer_wanted(limits.quantity, job)
        elif move is Move.ASK_TERMS:
            english, hindi = lines.terms_wanted(limits.quantity, limits.needed_by, job)
        elif move is Move.REPEAT_BACK:
            order = _order(offer, task["item"], terms, job)
            english, hindi = lines.repeat(
                order, offer.price_paise, offer.quantity, offer.delivery_date, terms, job
            )
        elif move is Move.ASK_DETAILS:
            hindi = _details_in_hindi(terms, limits, job.buys)
            english = _details_in_english(terms, limits, job.buys)
        because = f", {reason.english}" if reason and not pushes else ""
        say = _wording(
            move, limits, offer, task["item"], terms, job, rival, rival_terms[0], because
        )
        return DeskReply(move, say, told, hindi, english)

    if same_round:
        return reply(Move.ASK_LOWER, talk.pushes[:-1])
    if rival is not None and _just_told_rival(db, conversation, offer):
        # The agent saved the same sentence twice, and has not said the other offer yet.
        return reply(Move.MENTION_RIVAL, talk.pushes[:-1])
    if offer.open_questions and _just_did(db, conversation, Move.ASK_DETAILS):
        return reply(Move.ASK_DETAILS)
    move = next_move(limits, talk, offer, rival)
    if move is Move.DECLINE and _just_did(db, conversation, Move.ASK_TERMS):
        return reply(Move.ASK_TERMS)
    if move is Move.REPEAT_BACK:
        repeats = db.execute(
            "SELECT COUNT(*) FROM desk_moves WHERE offer_id = ? AND move = 'REPEAT_BACK'",
            (offer_id,),
        ).fetchone()[0]
        if repeats >= MAX_REPEATS:
            # They never said yes. The offer stays unconfirmed, so nobody can use it.
            move = Move.HOLD
    answer = reply(move)
    db.execute(
        "UPDATE conversations SET terms_asks = terms_asks + ?, price_asks = price_asks + ?,"
        " lowest_rival_told = COALESCE(?, lowest_rival_told) WHERE id = ?",
        (
            move is Move.ASK_TERMS,
            move is Move.ASK_LOWER,
            answer.rival_price_paise,
            conversation["id"],
        ),
    )
    db.execute(
        "INSERT INTO desk_moves VALUES (?, ?, ?, ?, ?, ?)",
        (
            new_id("move"),
            conversation["id"],
            offer_id,
            move.value,
            answer.rival_price_paise,
            to_text(now()),
        ),
    )
    return answer
