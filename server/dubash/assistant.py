"""Dubash as one voice in the computer: a request goes in, and a decision comes out.

It asks only for what it cannot know, then plans, searches, talks, bargains and calls back by
itself. It speaks again when there is a result. Saying yes to that result is the only approval,
and it counts for exactly the offer that was spoken.
"""

import json
import logging
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from fastapi import HTTPException

from .chat import NAMES_LANGUAGE, NotUnderstood, Reply, promises_work, talk
from .clock import india_today, now, to_text
from .config import Settings
from .consent import leaves_it, says_yes
from .conversations.manager import ConversationManager, NotPossible
from .conversations.store import clearly_english
from .credits import SpendingRefused
from .db import connect, transaction
from .desk.approvals import ApprovalRefused
from .desk.brief import NOBODY, spoken_date
from .desk.follow_ups import next_call
from .desk.jobs import count_of
from .desk.offers import best_offers, prices_given, talks_that_count
from .desk.prices import numbers_said
from .desk.sense import Sense, judge, meant_thousands, roughly
from .desk.terms import TOPICS, Needs, load_terms
from .desk.units import ANY as ANY_UNIT
from .desk.units import all_of, per_one, thing_of, unit_of
from .dozens import price_of_a_dozen
from .finder.suppliers import find_suppliers
from .finder.web import SearchFailed
from .languages import LANGUAGES, language_of_request
from .money import format_rupees, rupees_to_paise, with_commas
from .numbers import with_digits
from .planner.amounts import price_per_unit
from .planner.days import day_named, day_relative, day_within, weekday_named
from .planner.plan import (
    PlanFailed,
    TaskCard,
    make_plan,
    mentions_price,
)
from .refused import refusal, refused_order
from .reporter.report import closest_offer, in_hindi, listed
from .requests import (
    NO_LIMIT_PAISE,
    Busy,
    NewTask,
    Shop,
    Supplier,
    TaskRefused,
    add_shops,
    add_task,
)
from .suppliers.market import estimate
from .weigh import (
    NOT_THE_PRICE,
    answer,
    dropped,
    in_full,
    offers_to_weigh,
    picked,
    price_wished,
    question_about,
    wants_less,
    without_name,
)

logger = logging.getLogger(__name__)

HOW_MANY = re.compile(r"\bhow many\b|\bquantity\b|कितने चाहिए|कितनी चाहिए|कितने पीस", re.IGNORECASE)
PRACTICE = {
    "buy": ("Sharma Store", "City Traders", "Gupta Traders", "Verma Stores"),
    "repair": ("Raju Repairs", "HomeFix", "Khan Services", "Verma Works"),
}
# Nobody said a day, so a week is meant. The result says which day it is.
USUAL_DAYS = 7
# Only a call this soon is waited for. Otherwise the user hears the result so far, because a
# real visitor waited minutes for one busy supplier and left without any result.
WAIT_FOR_CALL = timedelta(minutes=1)
MOST_WORDS = 2000
WORD = re.compile(r"[A-Za-z][A-Za-z']+")
# What is kept about a person for the next time.
MOST_LINES = 200
MOST_LIKES = 12
MOST_JOBS = 8
FACTS = ("name", "place", "language")
# After this many questions about the price, Dubash asks the suppliers without one.
MOST_PRICE_ASKS = 2
QUEUE_SECONDS = 5
FOR_ALL_TOGETHER = re.compile(
    r"\b(?:total|all|together|sab|sabhi|poore|pure|kul|saare)\b|(?<![\u0900-\u0963])कुल|सब|पूरे|सारे|टोटल",
    re.IGNORECASE,
)
IN_TOTAL = re.compile(
    r"\b(?:in )?total\b|\baltogether\b|\b(?:for|in) all\b|\b(?:kul|total) (?:mila\w*|budget)\b"
    r"|(?<![\u0900-\u0963])कुल|टोटल|सब मिला",
    re.IGNORECASE,
)
WANTS = re.compile(
    r"\b(?:i |we )?(?:need|want|buy|order|get me|find me|looking for|repair|fix|require)\b"
    r"|\b(?:chahiye|chaahiye|chahie|mangwa\w*|kharid\w*|theek kar\w*|dila do)\b"
    r"|चाहिए|चाहिये|मँगवा|मंगवा|ख़रीद|खरीद|ठीक कर|मरम्मत|दिला द|हवा आहे|हवी|हवे|पाहिजे|লাগবে|চাই|দরকার"
    r"|வேண்டும்|కావాలి|ಬೇಕು|വേണം|જોઈએ|ਚਾਹੀਦ|ଦରକାର",
    re.IGNORECASE,
)
HOW_MUCH = re.compile(
    r"\b(?:how much|what (?:is|does|would|will)|how do|why|kitne ka|kitna)\b|कितने का|कितना|क्यों",
    re.IGNORECASE,
)
NAMED_LIMIT = re.compile(
    r"(?:\b(?:budget|max(?:imum)?|at most|limit|up ?to|not more than)\b|बजट|ज़्यादा से ज़्यादा|अधिकतम)"
    r"\s*(?:is|of|hai|है)?\s*(?:₹|rs\.?)?\s*((?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?)(?![\d%])",
    re.IGNORECASE,
)
# "iPhone for ten rupees" leaves out "I want".
THING_FOR = re.compile(
    r"(?!i\b|my\b|he\b|she\b|we\b|they\b|it\b|this\b|that\b)[^?.!,]{3,60}?\s"
    r"(?:for|under|below|within|at)\s(?:₹|rs\.?|[a-z\d,]+)[^?.!]{0,30}[?.!]?",
    re.IGNORECASE,
)
# "900 se zyada nahi" and "not above 900".
NOT_MORE = re.compile(
    r"(?:₹|rs\.?)?\s*((?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?)\s*(?:rupees|rupaye|rs|रुपये|रुपए)?\s*"
    r"(?:(?:se|से)\s+(?:zy?aa?da|jy?aa?da|upar|ऊपर|ज़्यादा|ज्यादा|अधिक)\s+(?:nahi\w*|na|mat|नहीं|ना|मत))",
    re.IGNORECASE,
)
FOR_EACH = re.compile(
    r"\b(?:each|per|apiece|for one|har ek|ek (?:ka|ke|ki))\b|प्रति|हर एक|एक (?:का|के|की)",
    re.IGNORECASE,
)
A_DAY_SAID = re.compile(
    r"\b(?:today|tomorrow|tonight|morning|evening|(?:mon|tues|wednes|thurs|fri|satur|sun)day|aaj|kal"
    r"|parso\w*|subah|shaam|sham|dopahar|raat)\b"
    r"|(?<![\u0900-\u0963])(?:आज|कल|शाम)|परसों|सुबह|दोपहर|वार को",
    re.IGNORECASE,
)
ABOUT_THE_DEAL = re.compile(
    r"\b(?:go (?:ahead|with|for)|confirm\w*|book\w*|take (?:it|this|that|the)|proceed|accept\w*"
    r"|lock\w*|finali[sz]e|close (?:it|this|that|the)|place (?:it|this|that|the)|order)\b"
    r"|आगे बढ़|पक्का|पक्की|बुक|ले लूँ|मंज़ूर|मंजूर|लॉक|फ़ाइनल|फाइनल|ऑर्डर",
    re.IGNORECASE,
)
# "Shall I ask them to confirm the warranty?" is another question.
MORE_WORK = re.compile(
    r"\b(?:ask|call|check|find|search|look|compare|bargain|negotiate|try|again)\b"
    r"|पूछ|कॉल|फ़ोन|पता कर|ढूँढ|खोज|तुलना|फिर से|दोबारा|मोल",
    re.IGNORECASE,
)
# "Now find me real shops for this", with an offer on the table, once lost the job.
REAL_SHOPS = re.compile(
    r"\b(?:find|show|give|get|list|search|look(?:ing)?|see|need|want|where)\b[^.?!]*?"
    r"\b(?:real|actual|genuine|local|nearby)\b[^.?!]*?\b(?:shops?|stores?|suppliers?|sellers?|dealers?)\b"
    r"|\basli (?:duka+n\w*|shops?|suppliers?)\b[^.?!]*\b"
    r"(?:dhoo?ndh\w*|dikha\w*|bata\w*|de do|chahiye|khoj\w*)"
    r"|असली (?:दुकान|सप्लायर|शॉप)[^।?!]*(?:ढूँढ|ढूंढ|दिखा|बता|खोज|दे दो|दीजिए|चाहिए)",
    re.IGNORECASE,
)
FOR_WHAT = re.compile(
    r"\b(?:shops?|stores?|suppliers?|sellers?|dealers?) (?:for|of|selling) "
    r"(?:the |a |an |some )?([^.,?!]+)"
    r"|([^\s।,]+) (?:के लिए|ke liye)",
    re.IGNORECASE,
)
THE_SAME = re.compile(
    r"^(?:this|that|it|these|those|them|me|us|same|is|us|mere|इस|उस|इन|उन|मेरे|हमारे)\S{0,3}(?:\s|$)",
    re.IGNORECASE,
)
NO_IDEA = re.compile(
    r"\b(?:don.?t know|no idea|not sure|no (?:limit|budget)|any price|you (?:tell|decide)|cheapest"
    r"|whatever|pata nahi|nahi pata|aap (?:hi )?(?:bata|batao|dekh)\w*|jo (?:sahi|theek) \w+)\b"
    r"|पता नहीं|नहीं पता|मालूम नहीं|जो (?:सही|ठीक)|आप (?:ही )?(?:बता|देख)|कोई सीमा नहीं|सबसे सस्ता",
    re.IGNORECASE,
)
# A longer no, such as "no, ask them for less", may want something else than an end.
PLAIN_NO_WORDS = 3

STOP = re.compile(
    r"\b(?:stop|cancel|forget it|leave it)\b|रुको|रुक जाओ|रद्द|बंद कर|रहने द|থামো|বাতিল|રોકો|રદ|ನಿಲ್ಲಿಸು|ರದ್ದು"
    r"|നിർത്തൂ|റദ്ദാക്കൂ|थांब|ବନ୍ଦ|ਰੁਕੋ|ਰੱਦ|நிறுத்து|ரத்து|ఆపు|రద్దు",
    re.IGNORECASE,
)
NEEDS = re.compile(
    r"\b(?:need|want|buy|get me|find|book|chahiye|mangwa\w*)\b|चाहिए|मँगवा|मंगवा|बुक", re.IGNORECASE
)
SAME_AGAIN = re.compile(
    r"\b(?:same|just|exactly)?\s*(?:as|like) (?:the )?last time\b"
    r"|\b(?:repeat|redo) (?:(?:my|the|that) )?(?:(?:last|previous|same) )?(?:order|job|one)\b"
    r"|\bsame (?:order|job|thing)?\s*(?:again|once more)\b"
    r"|\bpichh?li baar (?:ki tarah|jais[aie]|wala)\b"
    r"|\bwahi (?:order|cheez|kaam|sab) (?:phir|fir|dobara)\b"
    r"|पिछली बार (?:की तरह|जैस[ाेी])|वही (?:ऑर्डर|सामान|काम|चीज़|चीज) (?:फिर|दोबारा)"
    r"|(?:मागच्या|मागील|गेल्या) वेळ\S*\s?(?:सारख|प्रमाणे)|मागच्या वेळेसारख|(?:पुन्हा|परत) तेच|तेच (?:पुन्हा|परत)"
    r"|(?:গতবারের|আগের বারের|আগের) মত|আবার (?:ওই )?একই|একই (?:\S+ )?আবার"
    r"|(?:ગયા|ગઈ|છેલ્લી) (?:વખત|વખતે|વખતની|વખતના|વાર)\S* (?:જેવ|જેમ)|ફરી(?:થી)? એ જ|એ જ (?:\S+ )?ફરી"
    r"|(?:ಕಳೆದ|ಹೋದ) (?:ಬಾರಿ|ಸಲ|ಸಾರಿ)\S*(?:ಂತೆ| ಹಾಗೆ| ತರಹ| ಥರ)|ಮತ್ತೆ ಅದೇ|ಅದೇ (?:\S+ )?ಮತ್ತೆ"
    r"|കഴിഞ്ഞ (?:തവണ|പ്രാവശ്യ)\S* ?പോലെ|വീണ്ടും അതേ|അതേ (?:\S+ )?വീണ്ടും"
    r"|(?:ଗତଥର|ଗତ ଥର|ପୂର୍ବଥର) (?:ପରି|ଭଳି)|ପୁଣି ସେହି|ସେହି (?:\S+ )?ପୁଣି"
    r"|ਪਿਛਲੀ ਵਾਰ (?:ਵਾਂਗ|ਦੀ ਤਰ੍ਹਾਂ|ਵਾਲ)|(?:ਦੁਬਾਰਾ|ਫਿਰ) ਉਹੀ|ਉਹੀ (?:\S+ )?(?:ਦੁਬਾਰਾ|ਫਿਰ)"
    r"|(?:போன|கடந்த|சென்ற) (?:தடவை|முறை) (?:மாதிரி|போல)|(?:மறுபடியும்|திரும்ப|மீண்டும்) அதே"
    r"|அதே (?:\S+ )?(?:மறுபடி|திரும்ப|மீண்டும்)"
    r"|(?:పోయిన|గత|కిందటి|క్రితం) ?సారి\S* ?(?:లాగ|లాగే|లా|మాదిరి)|మళ్[ళల]ీ అదే|అదే (?:\S+ )?మళ్[ళల]ీ",
    re.IGNORECASE,
)
DID_YOU_CALL = re.compile(
    r"\bdid you (?:\w+ )?(?:compare|call|ask|contact|speak|talk|check)\b"
    r"|\bhow did you (?:compare|choose)\b|\bwh(?:o|ich shops?) did you (?:call|ask)\b"
    r"|\bkis(?:ko|se)\b[^?]*\b(?:call|poo?chha|baat)\b|किस(?:को|से)[^?]*(?:कॉल|पूछा|बात की)"
    r"|(?:तुलना|कॉल) (?:की|किया)\s*(?:क्या)?\s*\?",
    re.IGNORECASE,
)
# Deleting cannot be undone, so "remove my old fan" must never count.
FORGET_ME = re.compile(
    r"\b(?:forget|delete|erase|clear|wipe|remove)\b(?:(?!\b(?:order|job|task|limit)\b)[^.?!]){0,30}?"
    r"\b(?:about me\b|(?:my|your) (?:data|memory|history|details|information)\b|you know\b"
    r"|(?:every|all)thing\W*$)"
    r"|\bmere baa?re (?:mein|me)\b[^.?!]{0,25}\b(?:bhool|bhul|mita|delete)\w*"
    r"|\bmujhe (?:bhool|bhul) ja\w*|\bsab (?:kuchh? )?(?:bhool|bhul) ja\w*"
    r"|\bmer[ai] (?:saar[ai] |sab )?(?:data|jaankari|jankari|memory|history)\b[^.?!]{0,15}"
    r"\b(?:bhool|bhul|mita|delete|hata)\w*"
    r"|मेरे बारे में[^।?!]{0,25}(?:भूल|मिटा|डिलीट)|(?:मुझे|सब कुछ|सब) भूल जा"
    r"|मेर[ाी] (?:सार[ाी] |सब )?(?:डेटा|डाटा|जानकारी|यादें)[^।?!]{0,15}(?:भूल|मिटा|हटा|डिलीट)",
    re.IGNORECASE,
)
SAVED_SO_FAR = re.compile(
    r"\bhow much (?:money )?(?:have|did|has) (?:you|dubash|it)\b[^.?!]{0,20}\bsaved?\b"
    r"|\bkitn[ae] (?:paise|paisa|rupa\w+)[^.?!]{0,30}\bbacha(?:ye|ya|ae)\b"
    r"|कितने (?:पैसे|रुपये)[^।?!]{0,30}बचाए",
    re.IGNORECASE,
)
MY_NAME = re.compile(
    r"\b(?:my name is|call me)\s+([A-Za-z][\w'-]{1,30})|मेरा नाम\s+(\S{2,30})", re.IGNORECASE
)

STEP_WORDS = {
    "live": "talking now",
    "offer": "gave an offer",
    "no_offer": "no offer within the limit",
    "busy": "busy, and you call back later",
    "human": "wants to talk to the person",
    "recording_refused": "did not want to be recorded",
    "ended": "the talk ended early",
}
QUESTIONS = {
    "item": ("what do you need", "आपको क्या चाहिए"),
    "quantity": ("how many do you need", "कितने चाहिए"),
    "price": ("what is the most you will pay for one", "एक के ज़्यादा से ज़्यादा कितने रुपये देंगे"),
    "job price": (
        "what is the most you will pay for the whole job",
        "पूरे काम के ज़्यादा से ज़्यादा कितने रुपये देंगे",
    ),
    "place": ("which area and town are you in", "आप किस इलाक़े और शहर में हैं"),
}


def load_needs_of(task: sqlite3.Row) -> Needs:
    return Needs(**json.loads(task["needs"]))


TERM_NAMES = {
    "warranty": ("a warranty", "वारंटी"),
    "bill": ("a GST bill", "जीएसटी बिल"),
    "gst": ("GST", "जीएसटी"),
    "delivery": ("delivery", "डिलीवरी"),
    "brand": ("the brand", "ब्रांड"),
}
ASK_THEM = re.compile(
    r"\b(?:ask|call|check with|find out|puch\w*|pucch\w*|poo?ch\w*|pata kar\w*|baat kar\w*)\b"
    r"|पूछ|पता कर|बात कर|विचार|फ़ोन कर|फोन कर",
    re.IGNORECASE,
)


def asks_shops_about(words: str) -> str | None:
    """The one term that Dubash should ask the shops about, or None."""
    if not ASK_THEM.search(words) or prices_given(words):
        return None
    return _topic(words)


def _topic(words: str) -> str | None:
    return next((one for one in TERM_NAMES if re.search(TOPICS[one], words, re.I)), None)


# "Aur warranty?" while an offer is open. "With a warranty" would be a wish.
SHORT_QUESTION = re.compile(
    r"^\W*(?:aur|or|and|what about|how about|और)\b.*|.*\?\s*$", re.IGNORECASE | re.DOTALL
)


ANOTHER_DAY = "Shall I ask the suppliers again, for"
WHAT_DAY = re.compile(
    r"\b(?:when|how soon|how fast|which day|what day|earliest|kab|kitne din)\b"
    r"|(?<![\u0900-\u0963])कब|कितने दिन",
    re.IGNORECASE,
)
GETS_THERE = re.compile(
    r"\b(?:deliver\w*|come|coming|bring|send|reach\w*|arrive\w*|get (?:it|them|this)|here"
    r"|bhej\w*|bhijwa\w*|pahun?ch\w*|mil|milega|milegi|aa|aayenge|aaenge|la)\b"
    r"|डिलीवर|डिलिवर|भेज|भिजवा|पहुँच|पहुंच|मिल|(?<![\u0900-\u0963])आ(?:\s|एँग|एंग)",
    re.IGNORECASE,
)
IS_ASKED = re.compile(
    r"\?|^\W*(?:(?:and|aur|so|ok(?:ay)?)\W+)?(?:can|could|will|would|does|do|is|are|kya)\b"
    r"|(?<![\u0900-\u0963])क्या(?![\u0900-\u0963])|\bsakt[aei]\b|सकत[ाेी]",
    re.IGNORECASE,
)


def asks_the_day(words: str, day: date | None) -> bool:
    if len(words.split()) > 14 or not GETS_THERE.search(words):
        return False
    return bool(WHAT_DAY.search(words) or (day and IS_ASKED.search(words)))


def asks_about_term(words: str) -> str | None:
    few = len(words.split()) <= 6 and not numbers_said(words)
    return _topic(words) if few and SHORT_QUESTION.match(words) else None


def term_said(terms: dict[str, Any], topic: str) -> tuple[str, str] | None:
    """What a shop said about it, in English and Hindi. None if it said nothing."""
    months = terms["warranty_months"]
    if topic == "warranty" and months is not None:
        if months:
            return (
                f"gives {months} month{'s' * (months != 1)} of warranty",
                f"{months} महीने की वारंटी देते हैं",
            )
        return "gives no warranty", "वारंटी नहीं देते"
    if topic == "bill" and terms["bill"] is not None:
        return (
            ("gives a GST bill", "जीएसटी बिल देते हैं")
            if terms["bill"]
            else ("gives no GST bill", "जीएसटी बिल नहीं देते")
        )
    if topic == "brand" and terms["brand"]:
        return f"has the brand {terms['brand']}", f"का ब्रांड {terms['brand']} है"
    return {
        ("gst", "included"): ("has GST in the price", "के दाम में जीएसटी शामिल है"),
        ("gst", "extra"): ("takes GST on top", "जीएसटी अलग से लेते हैं"),
        ("gst", "none"): ("takes no GST", "जीएसटी नहीं लेते"),
        ("delivery", "included"): ("has delivery in the price", "के दाम में डिलीवरी शामिल है"),
        ("delivery", "extra"): ("takes delivery on top", "डिलीवरी का अलग से लेते हैं"),
        ("delivery", "none"): ("does not deliver", "डिलीवरी नहीं करते"),
    }.get((topic, terms.get(topic)))


def _words(card: TaskCard) -> set[str]:
    return set(thing_of(card.item or "").lower().split()) - {
        "the",
        "a",
        "an",
        "of",
        "repair",
        "new",
    }


def one_of(words: str, *names: str | None) -> bool:
    """ "An iPhone" is one iPhone. "700 for one chair" and "a few chairs" are not."""
    things = {
        re.escape(word)
        for name in names
        for word in re.findall(r"[^\W\d_][\w\u0900-\u0963]{2,}", name or "")
    }
    return bool(things) and bool(
        re.search(
            r"(?<![\w\u0900-\u0963])(?<!for )(?<!per )(?<!price of )(?<!cost of )"
            r"(?:an?|one|ek|एक)\s+"
            r"(?!(?:few|lot|dozen|couple|pair|hundred|thousand|pack|box|set|packet|darjan|दर्जन)\b)"
            rf"(?:[\w\u0900-\u0963]+\s+){{0,4}}?(?:{'|'.join(things)})(?![\w\u0900-\u0963])"
            r"(?!\s*(?:ka|ke|ki|का|के|की)(?![\w\u0900-\u0963]))",
            words,
            re.IGNORECASE,
        )
    )


def _same(old: TaskCard, card: TaskCard) -> bool:
    """The model may add a word to the item, which changes nothing."""
    before, after = _words(old), _words(card)
    same_unit = unit_of(old.item or "") is unit_of(card.item or "")
    return (
        same_unit
        and (before <= after or after <= before)
        and all(
            getattr(old, name) == getattr(card, name)
            for name in ("quantity", "needed_by", "max_price_rupees", "needs", "can_offer")
        )
    )


def _changes(old: TaskCard, card: TaskCard) -> tuple[str, str]:
    """Each change aloud, so that a wrong one can be put right at once."""
    english, hindi = [], []
    if (card.item, card.quantity) != (old.item, old.quantity):
        spoken = card.item_spoken or card.item
        repair = card.job == "repair"
        english.append(card.item if repair else count_of(card.quantity or 1, card.item))
        hindi.append(spoken if repair else count_of(card.quantity or 1, spoken))
    if card.needed_by and card.needed_by != old.needed_by:
        day = f"{card.needed_by.day} {card.needed_by:%B}"
        english.append(f"by {day}")
        hindi.append(f"{in_hindi(day)} तक")
    if card.max_price_rupees and card.max_price_rupees != old.max_price_rupees:
        english.append(f"at most ₹{card.max_price_rupees}")
        hindi.append(f"ज़्यादा से ज़्यादा ₹{card.max_price_rupees}")
    return ", ".join(english), ", ".join(hindi)


def _about_the_limit(card: TaskCard, usual: int | None) -> tuple[str, str]:
    """A word about a limit that is somewhat low or far too high."""
    if not card.max_price_rupees:
        return (
            " You did not name a limit, so I will look for the lowest.",
            " आपने सीमा नहीं बताई, इसलिए मैं सबसे कम दाम ढूँढूँगी।",
        )
    if usual is None:
        return "", ""
    about = with_commas(roughly(usual))
    sense = judge(rupees_to_paise(card.max_price_rupees), usual, card.quantity or 1)
    if sense is Sense.LOW:
        return (
            f" My rough guess of the usual price is ₹{about}, so it may be hard to get.",
            f" मेरे अंदाज़े से आम दाम क़रीब ₹{about} है, इसलिए यह मुश्किल हो सकता है।",
        )
    if sense is Sense.HIGH:
        return (
            f" My rough guess of the usual price is only ₹{about}, so I will try for much less.",
            f" मेरे अंदाज़े से आम दाम क़रीब ₹{about} ही है, इसलिए मैं काफ़ी कम की कोशिश करूँगी।",
        )
    return "", ""


def _starting(card: TaskCard, task: NewTask, usual: int | None) -> tuple[str, str]:
    """What Dubash understood, so that a mistake can be put right at once."""
    repair, day = card.job == "repair", f"{task.needed_by.day} {task.needed_by:%B}"
    most, needs = card.max_price_rupees, card.needs
    most = most and with_commas(rupees_to_paise(most))
    wanted, each = (
        card.item if repair else count_of(task.quantity, card.item),
        per_one(card.item, repair),
    )
    english = [f"{wanted}, by {day}"]
    spoken = card.item_spoken or card.item
    hindi = [f"{spoken if repair else count_of(task.quantity, spoken)}, {in_hindi(day)} तक"]
    if most:
        english.append(f"at most ₹{most} {'in all' if repair else each[0].strip()}")
        hindi.append(f"{each[1]}ज़्यादा से ज़्यादा ₹{most}")
    if must := needs.in_words():
        english.append(f"with {' and '.join(must)}")
        words = ["जीएसटी बिल"] if needs.bill else []
        if needs.warranty_months:
            some = needs.warranty_months == 1
            words.append("वारंटी" if some else f"{needs.warranty_months} महीने की वारंटी")
        if needs.brand:
            words.append(f"{needs.brand} ब्रांड")
        if needs.delivery:
            words.append("डिलीवरी")
        hindi.append(f"{' और '.join(words)} के साथ")
    free = _about_the_limit(card, usual)
    return (
        f"I am on it: {', '.join(english)}.{free[0]} I will tell you when I have a result.",
        f"ठीक है, मैं काम पर लग गई हूँ: {', '.join(hindi)}।{free[1]} नतीजा मिलते ही बताऊँगी।",
    )


def job_in_words(job: dict[str, Any], only_request: bool = False) -> str:
    unit = unit_of(job["item"])
    each = (
        "for the whole job"
        if job["job"] == "repair"
        else f"for one{f' {unit.one}' if unit else ''}"
    )
    parts = [
        count_of(job["quantity"], job["item"]) if unit else f"{job['quantity']} x {job['item']}"
    ]
    if job["place"]:
        parts.append(f"in {job['place']}")
    if job["limit"]:
        parts.append(f"at most {job['limit']} rupees {each}")
    if needs := Needs(**(job.get("needs") or {})).in_words():
        parts.append(f"with {' and '.join(needs)}")
    if only_request:
        return ", ".join([*parts, *(job.get("facts") or [])])
    if job["best"]:
        parts.append(f"best offer {job['best']} rupees from {job['supplier']}")
    return ", ".join(parts) + f". On {job['day']}, {job['ended']}."


@dataclass
class Line:
    """Something that Dubash says aloud."""

    number: int = 0
    text: str = ""
    language: str = "Hindi"
    # The person may well say something back, so the microphone opens again.
    listen: bool = False


@dataclass
class Assistant:
    manager: ConversationManager
    database: Any
    llm: Any
    search: Any = None
    speech: Any = None
    translator: Any = None
    # The website searches only for those who ask, because the free search has a limit.
    search_first: bool = True
    voice: bool = False
    # Another number tells the browser that Dubash was restarted and has forgotten the talk.
    born: str = field(default_factory=lambda: secrets.token_hex(4))
    # Counts this step towards a website visitor's daily share, and refuses if it is used up.
    count: Callable[[str], None] = lambda what: None
    state: str = "idle"
    line: Line = field(default_factory=Line)
    task: str | None = None
    _said: list[str] = field(default_factory=list)
    # The whole conversation, for the model that chats. `_said` holds only the request.
    _chat: list[dict[str, Any]] = field(default_factory=list)
    _asked: int = 0
    _offer: str | None = None
    _card: TaskCard | None = None
    # What the last question asked for.
    _lacking: list[str] = field(default_factory=list)
    _price_asks: int = 0
    # A highest price that made no sense: the item, the limit, what is wrong with it, and what
    # the user may have meant instead.
    _doubted: tuple[str, str, Sense, str | None] | None = None
    # What it usually costs, for the words at the start.
    _usual: int | None = None
    # A question that the model asked by itself, such as "Shall I ask about the warranty?". A yes
    # after it is not a yes to the offer.
    _proposal: str | None = None
    # The day that a yes to the proposal would ask for.
    _day_wished: date | None = None
    # A job that waits until fewer others run, and when it was last tried.
    _queued: tuple[TaskCard, str | None] | None = None
    _tried_at: float = 0.0
    # The user asked for an earlier job again, so Dubash says what that means.
    _again: bool = False
    # The price before the user wished for less, the price that they wished, and who is asked.
    _wished: tuple[int, int | None, list[str]] | None = None
    _cost_before: dict[str, int] = field(default_factory=dict)
    # The earlier job that the user wants again.
    _repeats: dict[str, Any] | None = None
    # A job that a restart stopped. A yes starts it again.
    _lost: list[str] = field(default_factory=list)
    # The other things of one request, for when this job is over, and the day they are needed.
    _next: list[str] = field(default_factory=list)
    _next_day: date | None = None
    _next_offered: bool = False
    # Said before the next line, such as "I do one thing at a time".
    _first: tuple[str, str] | None = None
    # When the person told Dubash to forget them, so that their browser forgets too.
    _forgot: str | None = None
    _report_at: str | None = None
    _said_waiting: bool = False
    _searching: threading.Thread | None = None
    _shops: int | None = None
    _search_failed: bool = False
    # The day of an earlier search, if these shops come from one.
    _found_on: date | None = None
    # For which job the search runs, and if its end must still be told.
    _searched: str | None = None
    _tell_shops: bool = False
    _asks_where: bool = False
    _lock: Any = field(default_factory=threading.RLock)

    # What the user says

    def hear(self, words: str) -> None:
        words = words.strip()[:MOST_WORDS]
        if not words:
            return
        with self._lock:
            self.look()
            if name := MY_NAME.search(words):
                self.remember(name=(name[1] or name[2]).strip(".,।"))
            language = language_of_request(words, self._language)
            before = self.about().get("language")
            if language == "English" and before and not clearly_english(words):
                language = before  # "Sabse sasta?" shows no language, so the talk goes on.
            if re.search(r"[\u0900-\u0d7f]{2}", words) or len(WORD.findall(words)) > 2:
                # Also a short "नहीं" shows the language. A short "OK" does not.
                self.remember(language=language)
            else:
                language = self.about().get("language", language)
            if FORGET_ME.search(words):
                self._forget_them(language)
                return
            self._write_down("you", words, language)
            if SAVED_SO_FAR.search(words):
                self._say(
                    "None yet. So far I have only practised with AI suppliers, so no real money was"
                    " spent or saved.",
                    "अभी तक कुछ नहीं। मैंने अब तक सिर्फ़ AI सप्लायरों के साथ अभ्यास किया है, इसलिए न असली पैसे"
                    " ख़र्च हुए, न बचे।",
                )
                return
            if self.state in ("deciding", "asking", "done") and self.task and self._weigh(words):
                return
            if not self.task and self.state in ("idle", "asking") and DID_YOU_CALL.search(words):
                self._say_nobody_called()
                return
            if self.task and self._about_real_shops(words):
                return
            if self.state == "deciding":
                self._decide(words)
            elif self.state in ("working", "confirming"):
                self._while_working(words)
            else:
                self._listen(words)

    def _forget_them(self, language: str) -> None:
        kept = self.memory()
        parts = [
            (("your name", "आपका नाम"), kept.get("name")),
            (("your place", "आपकी जगह"), kept.get("place")),
            (("what you like", "आपकी पसंद"), kept["likes"]),
            (("your earlier jobs", "आपके पुराने काम"), kept["jobs"]),
            (("our talk", "हमारी बातचीत"), True),
        ]
        gone = [names for names, there in parts if there]
        self.forget()
        self.remember(language=language)
        english, hindi = (
            listed([one[at] for one in gone], last) for at, last in ((0, "and"), (1, "और"))
        )
        busy = self.state in ("working", "confirming", "deciding")
        self._say(
            f"Done. I have deleted {english}."
            + (" The job that is open now goes on. Say stop to end it too." if busy else ""),
            f"हो गया। मैंने {hindi} मिटा दिए हैं।"
            + (" जो काम अभी खुला है, वह चलता रहेगा। उसे भी रोकना हो, तो रुको कहिए।" if busy else ""),
        )

    def _refuses(self, card: TaskCard, words: str) -> bool:
        """Weapons, alcohol and the like are refused before any question about the price."""
        kind = refused_order(card.item, words)
        if not kind:
            return False
        self._forget_request()
        self._next = []
        self._say(*refusal(kind))
        return True

    def _one_at_a_time(self, card: TaskCard) -> None:
        """Two things in one request: the first one now, and the others later."""
        if not card.other_things or not card.item or not card.first_words:
            return
        first = card.first_words
        self._said[-1] = first if first.startswith("User:") else f"User: {first}"
        self._next, self._next_day = list(card.other_things), card.needed_by
        later, later_hindi = listed(self._next, "and"), listed(self._next, "और")
        own = card.item_spoken or card.item
        if card.job == "buy" and card.quantity:
            own = count_of(card.quantity, own)
        self._first = (
            f"I do one thing at a time, so I start with the {thing_of(card.item)}."
            f" After that comes: {later}. ",
            f"मैं एक बार में एक ही काम करती हूँ, इसलिए पहले {own}। उसके बाद: {later_hindi}। ",
        )

    def _offer_next(self) -> tuple[str, str]:
        """The other things of the request, once the first job is over."""
        if not self._next:
            return "", ""
        self._next_offered = True
        return (
            f" You also asked for {self._next[0]}. Shall I start with that now?",
            f" आपने {self._next[0]} के लिए भी कहा था। क्या मैं अब वह शुरू करूँ?",
        )

    def _start_next(self, words: str) -> bool:
        if not self._next_offered:
            return False
        self._next_offered = False
        answer = says_yes(words)
        if answer is None:
            return False
        first, *rest = self._next
        self._next = rest
        self._forget_request()
        if not answer:
            self._next = []
            self._say("All right, I will leave it.", "ठीक है, रहने देते हैं।")
            return True
        day = self._next_day
        by = f"by {day.day} {day:%B}" if day and day >= india_today() else ""
        if by and self._language == "Hindi":
            by = f"{in_hindi(f'{day.day} {day:%B}')} तक"
        self._request(", ".join(filter(None, (first, by))), going_on=True)
        return True

    def _say_nobody_called(self) -> None:
        """ "Did you compare the shops?", before any job has started."""
        english, hindi = "I have called nobody yet.", "मैंने अभी किसी को कॉल नहीं किया है।"
        if self.state == "asking" and self._lacking:
            english += (
                f" First tell me, {', and '.join(self._question(one)[0] for one in self._lacking)}?"
            )
            hindi += f" पहले बताइए, {', और '.join(self._question(one)[1] for one in self._lacking)}?"
        self._say(english, hindi)

    def _write_down(self, who: str, text: str, language: str, offer: Any = None) -> None:
        self._chat.append(
            {
                "who": who,
                "text": text,
                "language": LANGUAGES[language].code,
                # The job that was going on, so the window can show its progress there.
                "task": self.task,
                "offer": offer,
            }
        )
        del self._chat[:-MOST_LINES]

    @property
    def _language(self) -> str:
        return self.about().get("language", "Hindi")

    def _talk(self, words: str) -> Reply | None:
        """What the model makes of the words, or None if it cannot help now."""
        language = self.about().get("language") or language_of_request(words, "Hindi")
        try:
            self.count("chat")
            reply = talk(
                self.llm,
                words,
                [
                    {
                        "role": "user" if line["who"] == "you" else "assistant",
                        "content": line["text"],
                    }
                    for line in self._chat[:-1]
                ],
                today=india_today(),
                now=self._situation(),
                memory=self._memory_in_words(),
                language=language,
                may_claim_deal=self.state == "done",
                offers=[
                    step
                    for step in (self._steps() if self.task else [])
                    if step.get("terms") and not step["left_out"]
                ],
                at_work=self.state in ("working", "confirming", "deciding"),
                deciding=self.state == "deciding",
            )
        except (NotUnderstood, SpendingRefused):
            return None
        except HTTPException:
            raise
        except Exception:
            logger.exception("The chat did not work")
            return None
        self.remember(name=reply.name or "", place=reply.place or "")
        if reply.remember:
            self._keep_likes(reply.remember)
        return reply

    def _reply(self, reply: Reply) -> None:
        asked = next((one["text"] for one in reversed(self._chat) if one["who"] == "you"), "")
        if NAMES_LANGUAGE.search(asked) or "language" not in self.about():
            # Only their own words change the language, and not a reply that slipped into another.
            self.remember(language=reply.language)
        self._speak(reply.reply, reply.language, listen=not reply.goodbye)
        # In the nine other languages, only the English one can be read.
        question = re.findall(r"[^.!?।]*\?", reply.english or reply.reply)
        self._proposal = question[-1].strip() if question else None

    def _listen(self, words: str) -> None:
        """Nothing is going on, or something is missing. Is this about a job, or just talk?"""
        if self._start_next(words):
            return
        lost, self._lost = self._lost, []
        if lost and says_yes(words):
            self._start_lost(lost)
            return
        # After "nobody could do it", a plain no ends the job.
        no = self.task and says_yes(words) is False and len(words.split()) <= PLAIN_NO_WORDS
        no = no or leaves_it(words)
        if self._said and self.state == "asking" and no:
            words = "leave it"
        if self._said and self.state == "asking" and STOP.search(words):
            self._request(words)
            return
        if self.state == "asking" and (self._answers_doubt(words) or self._accepts(words)):
            return
        proposal = self._proposal
        if self.state in ("idle", "done") and (job := self._same_again(words)):
            if self.state == "done":
                self._forget_request()
            self._repeat(job)
            self._request(words)
            return
        reply = self._talk(words)
        if reply and reply.shops and self.task:
            self._look_for_shops()
            return
        if reply and reply.kind == "talk" and self._is_a_request(words, reply):
            reply = None
        if reply and reply.kind == "talk" and not self._answers(words, reply):
            self._reply(reply)
            if not reply.reply.endswith("?"):
                self._proposal = proposal
            return
        if reply and reply.again is not None and self._says_it_all(words):
            reply.again = None
        if reply and reply.again is not None and says_yes(words) and not proposal:
            # "Yes, go ahead" once started an earlier job again, with nobody asking for it.
            self._say(
                "Nothing is waiting for a yes right now. What do you need?",
                "अभी ऐसा कुछ नहीं है जिसे पक्का करना हो। आपको क्या चाहिए?",
            )
            return
        if reply and reply.again is not None:
            jobs = self.memory()["jobs"]
            if 1 <= reply.again <= len(jobs):
                if self.state == "done":
                    self._forget_request()
                self._repeat(jobs[reply.again - 1])
        self._request(words, reply)

    def _same_again(self, words: str) -> dict[str, Any] | None:
        """The model once promised "the same as last time" and started nothing."""
        jobs = self.memory()["jobs"]
        if not jobs or not SAME_AGAIN.search(words) or HOW_MUCH.search(words):
            return None
        return next((job for job in reversed(jobs) if one_of(words, job["item"])), jobs[-1])

    @staticmethod
    def _says_it_all(words: str) -> bool:
        """What they want, how many and at what price. The model once took it for an earlier job."""
        return bool(
            WANTS.search(words)
            and prices_given(words)
            and len(numbers_said(words)) > 1
            and not re.search(
                r"\b(?:same|again|wahi|phir|fir|dobara)\b|वही|फिर|दोबारा", words, re.I
            )
        )

    def _repeat(self, job: dict[str, Any]) -> None:
        self._said.append(f"The user means this earlier job: {job_in_words(job, True)}")
        self._again, self._repeats = True, job

    def _is_a_request(self, words: str, reply: Reply) -> bool:
        """ "I need a gold coin, max 5000" is a job, whatever the model calls it."""
        if self.state not in ("idle", "done") or reply.goodbye or HOW_MUCH.search(words):
            return False
        limit = prices_given(words.replace("?", " ")) or self._named_limit(words)
        if limit and self.state == "idle" and THING_FOR.fullmatch(words.strip()):
            return True
        return bool(limit and WANTS.search(words))

    def _only_answers(self, words: str) -> bool:
        """ "900 for one" alone was once planned as a geyser, which is an example in the prompt."""
        if WANTS.search(words) or len(words.split()) > 7:
            return False
        limit = prices_given(words) or self._named_limit(words)
        return bool(limit or numbers_said(words) or A_DAY_SAID.search(words))

    def _answers(self, words: str, reply: Reply) -> bool:
        """ "Kal subah" and "800" answer an open question, whatever the model calls them."""
        if self.state != "asking" or "?" in words or reply.goodbye or self.task:
            return False
        return bool(self._lacking and (prices_given(words) or A_DAY_SAID.search(words)))

    def _accepts(self, words: str) -> bool:
        """A yes to something that Dubash proposed, or to the lowest price after no good offer."""
        if not self.task or not says_yes(words):
            return False
        if self._proposal and self._change(words, None, accepted=self._proposal):
            return True
        db = connect(self.database)
        try:
            closest = closest_offer(db, self.task)
        finally:
            db.close()
        if not closest or closest["problems"]:
            return False
        price = with_commas(closest["all_in_paise"])
        if self._proposal and price in self._proposal:
            return False
        card = self._card
        each = per_one(card.item, card.job == "repair")[0] if card else " each"
        self._say(
            f"The lowest price was ₹{price}{each}, above your limit. Shall I ask"
            f" again with ₹{price} as the most you will pay?",
            f"सबसे कम दाम ₹{price} था, जो आपकी सीमा से ज़्यादा है। क्या मैं ज़्यादा से ज़्यादा"
            f" ₹{price} के साथ फिर पूछूँ?",
        )
        self._proposal = f"Is {price} rupees the most that you will pay now?"
        return True

    def pick_up(self, lines: list[dict[str, str]], request: list[str], working: bool) -> None:
        """After a restart, the person's own browser brings back the talk and the open request."""
        with self._lock:
            if self._chat or self.task or self._said:
                return
            for line in lines[-MOST_LINES:]:
                self._write_down(line["who"], line["text"], line["language"])
            if not request:
                return
            if not working:
                # A question was open, so the next words answer it.
                self._said, self._asked, self.state = list(request), 1, "asking"
                return
            self._lost = [line for line in request if line.startswith("User:")]
            wanted = " ".join(line.removeprefix("User:").strip() for line in self._lost)[:200]
            self._say(
                f'I was restarted, and that stopped your job: "{wanted}". Nothing was ordered.'
                " Shall I start it again?",
                f"मैं बीच में फिर से चालू हुई, इसलिए आपका काम रुक गया: “{wanted}”। कुछ ऑर्डर नहीं हुआ है।"
                " क्या मैं इसे फिर से शुरू करूँ?",
            )

    def _start_lost(self, request: list[str]) -> None:
        self.count("plan")
        try:
            card = make_plan(self.llm, "\n".join(request), india_today())
        except (PlanFailed, SpendingRefused) as problem:
            self._say(str(problem), "मैं समझ नहीं पाई। कृपया फिर से कहिए।")
            return
        self._said = request
        self._go_on(card, None)

    def _weigh(self, words: str) -> bool:
        """ "Why this one?" and "which was the cheapest?" are answered from the saved offers."""
        db = connect(self.database)
        try:
            offers, silent = offers_to_weigh(db, self.task)
            task = db.execute("SELECT * FROM tasks WHERE id = ?", (self.task,)).fetchone()
            gone = [
                row["name"]
                for row in db.execute(
                    "SELECT name FROM left_out JOIN contacts ON contacts.id = contact_id"
                    " WHERE task_id = ?",
                    (self.task,),
                )
            ]
        finally:
            db.close()
        asked = question_about(words, [one["name"] for one in offers] + silent)
        if not asked:
            return False
        most, repair = task["max_price_paise"], task["job"] == "repair"
        english, hindi = answer(asked, offers, silent, self._offer, most, repair, task["item"])
        if gone and asked.kind in ("list", "compare"):
            english += f" {' and '.join(gone)} {'are' if gone[1:] else 'is'} out, as you wished."
            hindi += f" {' और '.join(gone)} को आपके कहने पर हटा दिया है।"
        if self.state == "deciding":
            chosen = next((one["name"] for one in offers if one["id"] == self._offer), None)
            english += f" Shall I go ahead with {chosen}?" if chosen else ""
            hindi += f" क्या मैं {chosen} के साथ आगे बढ़ूँ?" if chosen else ""
        elif self.state == "asking":
            english += " What is the most that you would pay now?"
            hindi += " अब आप ज़्यादा से ज़्यादा कितना देंगे?"
        self._say(english, hindi)
        return True

    def _wishes_for_less(self, words: str, sure: bool = False) -> bool:
        """The best shops are called once more. No offer is given up for it."""
        offer = self._offer_facts(self._offer)
        # The model once took "why this one?" for a wish.
        sure = sure and not NOT_THE_PRICE.search(words)
        if not offer or not (sure or wants_less(words, offer["price_paise"])):
            return False
        price = with_commas(offer["price_paise"])
        wished = price_wished(words, offer["price_paise"])
        stays = (
            f"The offer from {offer['supplier']} at ₹{price} is still open. Shall I go ahead?",
            f"{offer['supplier']} का ₹{price} वाला ऑफ़र अभी खुला है। क्या मैं आगे बढ़ूँ?",
        )
        cost_before = self._costs()
        try:
            self.count("talk")
            names = self.manager.bargain_again(self.task)
        except Busy:
            self._say(
                f"I am helping others right now, so I cannot call again this minute. {stays[0]}",
                f"अभी मैं औरों की मदद कर रही हूँ, इसलिए इस पल फिर कॉल नहीं कर सकती। {stays[1]}",
            )
            return True
        except HTTPException as refused:
            self._say(f"{refused.detail} {stays[0]}", f"{refused.detail} {stays[1]}")
            return True
        except NotPossible as problem:
            self._say(f"{problem} {stays[0]}", f"{problem} {stays[1]}")
            return True
        if not names:
            self._say(
                "I have already asked the best suppliers a second time, and they will not go lower."
                f" {stays[0]}",
                f"मैं सबसे अच्छे सप्लायरों से दोबारा पूछ चुकी हूँ, वे और कम नहीं करेंगे। {stays[1]}",
            )
            return True
        self._wished = (offer["price_paise"], wished, names)
        self._cost_before = cost_before
        self.state, self._report_at = "working", None
        self._say(
            f"All right, I am asking {' and '.join(names)} once more for less. The ₹{price} offer"
            f" from {offer['supplier']} stays open.",
            f"ठीक है, मैं {' और '.join(names)} से एक बार और कम करने को पूछ रही हूँ।"
            f" {offer['supplier']} का ₹{price} वाला ऑफ़र बना रहेगा।",
        )
        return True

    def _after_wish(self, offer: str | None) -> dict[str, str]:
        """What the second calls brought, before the result itself."""
        before, wished, names = self._wished
        now_paise = (self._offer_facts(offer) or {}).get("price_paise", before)
        missed = [name for name in names if name in self._not_reached()]
        names = [name for name in names if name not in missed]
        asked, asked_hindi = " and ".join(names), " और ".join(names)
        if not names:
            english = "I called again, but got no answer this time."
            hindi = "मैंने फिर कॉल किया, पर इस बार जवाब नहीं मिला।"
        elif now_paise < before:
            english = (
                f"I asked {asked} again, and it is ₹{with_commas(before - now_paise)} less now."
            )
            hindi = f"मैंने {asked_hindi} से फिर पूछा, और दाम ₹{with_commas(before - now_paise)} कम हुआ।"
        elif now_paise > before:
            english = f"I asked {asked} again, but nobody went lower."
            hindi = f"मैंने {asked_hindi} से फिर पूछा, पर कोई और कम नहीं हुआ।"
        else:
            english = f"I asked {asked} again, but the best price stays the same."
            hindi = f"मैंने {asked_hindi} से फिर पूछा, पर सबसे अच्छा दाम वही रहा।"
        if names and missed:
            english += f" I could not speak to {' and '.join(missed)} this time."
            hindi += f" इस बार {' और '.join(missed)} से बात नहीं हो पाई।"
        costs = self._costs()
        for name in names:
            old, new = self._cost_before.get(name), costs.get(name)
            if old and new and new > old:
                english += (
                    f" {name} named more extra costs this time, so it is ₹{with_commas(new)} in the"
                    f" end, and not ₹{with_commas(old)}."
                )
                hindi += (
                    f" {name} ने इस बार ऊपर का ख़र्च ज़्यादा बताया, इसलिए कुल मिलाकर ₹{with_commas(new)}"
                    f" होता है, ₹{with_commas(old)} नहीं।"
                )
        if names and wished and wished < now_paise:
            english += f" Nobody will do it for ₹{with_commas(wished)}."
            hindi += f" ₹{with_commas(wished)} में कोई तैयार नहीं है।"
        return {"English": english + " ", "Hindi": hindi + " "}

    def _costs(self) -> dict[str, int]:
        """What one costs in the end at each shop, as far as it is known now."""
        return {one["who"]: one["all_in_paise"] for one in self._steps() if one.get("all_in_paise")}

    def _not_reached(self) -> set[str]:
        """The shops whose second call was cut off, or who had no time for it."""
        db = connect(self.database)
        try:
            return {
                row["name"]
                for row in db.execute(
                    "SELECT name FROM conversations JOIN contacts ON contacts.id = contact_id"
                    " WHERE task_id = ? AND improves_offer IS NOT NULL"
                    " AND (conversations.state = 'interrupted' OR outcome IS NULL"
                    " OR outcome = 'busy')",
                    (self.task,),
                )
            }
        finally:
            db.close()

    def _decide(self, words: str) -> None:
        if self._leaves_out(words):
            return
        answer, over = says_yes(words), leaves_it(words)
        if answer is None and (offer := self._offer_facts(self._offer)):
            answer = says_yes(without_name(words, offer["supplier"])) or None
        if answer and self._proposal and not self._is_the_deal(self._proposal):
            # "Shall I ask about the warranty?" "Yes" must never confirm the deal.
            if self._change(words, None, accepted=self._proposal):
                return
            self._say(
                "Do you mean the offer that I told you? Shall I go ahead with it?",
                "क्या आप उसी ऑफ़र की बात कर रहे हैं जो मैंने बताया? क्या मैं उसे पक्का करूँ?",
            )
            return
        if not answer:
            # Only the very next words answer it. A later yes is for the offer.
            self._proposal = None
        if not (answer or over) and self._takes_another(words):
            return
        if not (answer or over) and self._tell_days(words):
            return
        if not (answer or over) and (topic := asks_shops_about(words) or asks_about_term(words)):
            self._tell_term(topic)
            return
        if not (answer or over) and self._wishes_for_less(words):
            return
        long_no = answer is False and len(words.split()) > PLAIN_NO_WORDS
        if answer is None or (long_no and not over):
            # The model may answer, or take a no for a no. Only code can take a yes.
            reply = self._talk(words)
            if reply and reply.shops:
                self._look_for_shops()
                return
            # With a number, the words may as well mean fewer pieces or another limit.
            less = reply and reply.less and not numbers_said(words)
            if less and self._wishes_for_less(words, sure=True):
                return
            if reply and reply.kind != "talk" and self._change(words, reply):
                return
            if reply and reply.decision == "no":
                answer = False
            elif reply and not promises_work(reply.checked):
                self._reply(reply)
                return
        if answer is None:
            self._say(
                "I did not catch a clear yes or no. Shall I go ahead?",
                "मुझे साफ़ हाँ या ना नहीं सुनाई दिया। क्या मैं आगे बढ़ूँ?",
            )
        elif answer:
            try:
                self.count("deal")
                self.manager.confirm_offer(self._offer)
                # The real shops are ready when the deal is confirmed.
                if self._shops is None:
                    self._search_now()
            except (NotPossible, ApprovalRefused) as problem:
                self._say(str(problem), str(problem))
                return
            self.state = "confirming"
            self._say("All right, I am confirming it now.", "ठीक है, मैं अभी पक्का करती हूँ।")
        else:
            self._keep_job("they said no to the offer")
            self._cancel()
            more = self._offer_next()
            self._say(
                "All right. Nothing was ordered." + more[0],
                "ठीक है। कुछ भी ऑर्डर नहीं हुआ है।" + more[1],
            )

    def _leaves_out(self, words: str) -> bool:
        """ "I don't want Sharma Store." It is really gone, and the next best offer is told."""
        db = connect(self.database)
        try:
            offers = offers_to_weigh(db, self.task)[0]
            if not (shop := dropped(words, offers)):
                return False
            with transaction(db):
                db.execute(
                    "INSERT OR IGNORE INTO left_out VALUES (?, ?)", (self.task, shop["contact_id"])
                )
                left = best_offers(db, self.task)
                if not left:
                    db.execute(
                        "UPDATE tasks SET state = 'NoGoodOffer' WHERE id = ?"
                        " AND state = 'AwaitingDealApproval'",
                        (self.task,),
                    )
            names = {one["id"]: one["name"] for one in offers}
            task = db.execute("SELECT * FROM tasks WHERE id = ?", (self.task,)).fetchone()
        finally:
            db.close()
        gone = shop["name"]
        if not left:
            self._offer, self.state = None, "asking"
            self._said.append(f"The user does not want {gone}. No other offer is that low.")
            self._say(
                f"All right, {gone} is out. Nobody else has an offer within your limit."
                " What is the most that you would pay now?",
                f"ठीक है, {gone} को हटा दिया। आपकी सीमा के अंदर और किसी का दाम नहीं है।"
                " अब आप ज़्यादा से ज़्यादा कितना देंगे?",
            )
            return True
        if self._offer == shop["id"] or self._offer not in names:
            self._offer = left[0]["id"]
        best = next(one for one in offers if one["id"] == self._offer)
        english, hindi = in_full(best, task["item"], task["job"] == "repair")
        self._say(
            f"All right, {gone} is out. The best offer left is from {best['name']}: {english}."
            f" Nothing is agreed yet. Shall I go ahead with {best['name']}?",
            f"ठीक है, {gone} को हटा दिया। अब सबसे अच्छा दाम {best['name']} का है: {hindi}।"
            f" अभी कुछ पक्का नहीं हुआ है। क्या मैं {best['name']} के साथ आगे बढ़ूँ?",
        )
        return True

    def _takes_another(self, words: str) -> bool:
        """ "City Traders" after two offers. It is told in full, and still needs its own yes."""
        db = connect(self.database)
        try:
            names = {one["id"]: one["name"] for one in offers_to_weigh(db, self.task)[0]}
            offers = [{**one, "name": names[one["id"]]} for one in best_offers(db, self.task)]
            task = db.execute("SELECT * FROM tasks WHERE id = ?", (self.task,)).fetchone()
        finally:
            db.close()
        shop = picked(words, offers, self._offer)
        if not shop:
            return False
        self._offer = shop["id"]
        english, hindi = in_full(shop, task["item"], task["job"] == "repair")
        self._say(
            f"{shop['name']} then: {english}. Nothing is agreed yet."
            f" Shall I go ahead with {shop['name']}?",
            f"ठीक है, {shop['name']}: {hindi}। अभी कुछ पक्का नहीं हुआ है।"
            f" क्या मैं {shop['name']} के साथ आगे बढ़ूँ?",
        )
        return True

    def _tell_days(self, words: str) -> bool:
        """ "Can they deliver tomorrow?" is about each shop's day, and not about the cost."""
        day, today = None, india_today()
        for read in (day_within, day_named, weekday_named, day_relative):
            day = day or read(words, today)
        if prices_given(words) or not asks_the_day(words, day):
            return False
        db = connect(self.database)
        try:
            offers, _ = offers_to_weigh(db, self.task)
            repair = db.execute("SELECT job FROM tasks WHERE id = ?", (self.task,)).fetchone()
        finally:
            db.close()
        repair = repair["job"] == "repair"
        if not offers:
            return False
        english, hindi = [], []
        for shop in sorted(offers, key=lambda one: one["delivery_date"]):
            by = date.fromisoformat(shop["delivery_date"])
            when = f"{by.day} {by:%B}"
            if repair:
                english.append(f"{shop['name']} can come on {when}")
                hindi.append(f"{shop['name']} {in_hindi(when)} को आ सकते हैं")
            elif shop["terms"].delivery == "none":
                english.append(f"{shop['name']} does not deliver, but has it ready by {when}")
                hindi.append(f"{shop['name']} के यहाँ से {in_hindi(when)} तक ख़ुद लेना होगा")
            else:
                english.append(f"{shop['name']} can deliver by {when}")
                hindi.append(f"{shop['name']} {in_hindi(when)} तक पहुँचा देंगे")
        in_time = day is None or any(
            date.fromisoformat(shop["delivery_date"]) <= day
            and (repair or shop["terms"].delivery != "none")
            for shop in offers
        )
        listed, listed_hindi = f"{'. '.join(english)}.", f"{'। '.join(hindi)}।"
        if in_time or day < today:
            first = next((one["name"] for one in offers if one["id"] == self._offer), None)
            more = f" with {first}" if first else ""
            self._say(
                f"{listed} Shall I go ahead{more}?",
                f"{listed_hindi} क्या मैं {f'{first} के साथ ' if first else ''}आगे बढ़ूँ?",
            )
            return True
        wanted = f"{day.day} {day:%B}"
        self._say(
            f"Nobody has promised {wanted} yet. {listed} Shall I ask them all again for {wanted}?",
            f"{in_hindi(wanted)} का वादा अभी किसी ने नहीं किया है। {listed_hindi}"
            f" क्या मैं सबसे {in_hindi(wanted)} के लिए फिर से पूछूँ?",
        )
        self._proposal, self._day_wished = f"{ANOTHER_DAY} {wanted}?", day
        return True

    def _tell_term(self, topic: str) -> None:
        """ "Ask them about the warranty again": what they said is told, and nothing is dropped."""
        shops = [one for one in self._steps() if one.get("price_paise") and not one["left_out"]]
        known = [(one["who"], said) for one in shops if (said := term_said(one["terms"], topic))]
        unsaid = [one["who"] for one in shops if not term_said(one["terms"], topic)]
        english = [f"{who} {said[0]}." for who, said in known]
        hindi = [f"{who} {said[1]}।" for who, said in known]
        name = TERM_NAMES[topic]
        if unsaid:
            english.append(f"{' and '.join(unsaid)} said nothing about {name[0]}.")
            hindi.append(f"{' और '.join(unsaid)} ने {name[1]} के बारे में नहीं बताया।")
        if known or not shops:
            english.append("The offer is still open. Shall I go ahead?")
            hindi.append("ऑफ़र अभी खुला है। क्या मैं आगे बढ़ूँ?")
        else:
            english.append(f"Shall I call them all again, with {name[0]} as a must?")
            hindi.append(f"क्या मैं {name[1]} ज़रूरी मानकर सबसे फिर से पूछूँ?")
        self._say(" ".join(english), " ".join(hindi))
        if not known and shops:
            self._proposal = f"Shall I ask the suppliers again? It must come with {name[0]}."

    def _while_working(self, words: str) -> None:
        if STOP.search(words) or leaves_it(words):
            self._cancel()
            self._next = []
            self._say("I have stopped. Nothing was ordered.", "मैंने रोक दिया। कुछ भी ऑर्डर नहीं हुआ है।")
        elif self._queued:
            self._say(
                "Your job is still in line. I will start it by myself in a moment.",
                "आपका काम अभी कतार में है। मैं उसे थोड़ी देर में अपने आप शुरू कर दूँगी।",
            )
        elif self.state == "working" and self._result():
            # There is an offer already, and only a call back is still to come.
            self._tell_result()
        elif reply := self._talk(words):
            changed = (
                reply.kind != "talk" and self.state == "working" and self._change(words, reply)
            )
            if not changed and reply.kind != "talk" and promises_work(reply.checked):
                self._say(
                    "I am still working on it, and nothing in the job has changed.",
                    "मैं अभी काम कर रही हूँ, और काम में कुछ नहीं बदला है।",
                )
            elif not changed:
                self._reply(reply)
        else:
            self._say(
                "I am still working on it. I will tell you when I have a result.",
                "मैं अभी काम कर रही हूँ। नतीजा मिलते ही बताऊँगी।",
            )

    def _cancel(self, keep_request: bool = False) -> None:
        if self.task:
            try:
                self.manager.cancel(self.task)
            except NotPossible:
                logger.info("The task had already ended")
        said = self._said
        self._forget_request()
        if keep_request:
            self._said = said

    def _forget_request(self) -> None:
        self.state, self.task, self._offer = "idle", None, None
        self._said, self._asked, self._shops, self._again = [], 0, None, False
        self._search_failed = self._tell_shops = self._asks_where = False
        self._lacking, self._card, self._price_asks = [], None, 0
        self._proposal, self._queued = None, None
        self._day_wished = None
        self._doubted_card: TaskCard | None = None
        self._doubted, self._usual = None, None
        self._wished, self._repeats = None, None

    @property
    def in_line(self) -> bool:
        return self._queued is not None

    # A new request

    def _new_job(self, words: str, reply: Reply | None) -> TaskCard | None:
        """The plan for these words alone, if they ask for something else than the open job."""
        if not (reply and reply.kind == "job" and self._card and self._card.item):
            return None
        if says_yes(words):
            return None  # "Yes, go ahead" names nothing new.
        if asks_shops_about(words):
            return None
        if self.state == "asking" and self._only_answers(words):
            return None
        self.count("plan")
        try:
            card = make_plan(self.llm, f"User: {words}", india_today())
        except (PlanFailed, SpendingRefused):
            return None
        if not card.item or (card.job == self._card.job and _words(card) & _words(self._card)):
            return None
        return card

    def _change(self, words: str, reply: Reply | None, accepted: str | None = None) -> bool:
        """Starts the job again with another limit, number, day or kind of thing.

        `accepted` is Dubash's own proposal, if the words are a yes to it.
        """
        old = self._card
        if not old or (says_yes(words) and not accepted):
            return False
        new = [f"Dubash asked: {accepted}"] if accepted else []
        new.append(f"User: {words}")
        if card := None if accepted else self._new_job(words, reply):
            if self.state == "working":
                self._say(
                    "I do one job at a time. Ask me for that again when this one is finished.",
                    "मैं एक बार में एक ही काम करती हूँ। यह पूरा हो जाए, तब वह फिर से बता दीजिए।",
                )
            else:
                self._keep_job("they said no to the offer")
                self._cancel()
                self._said.append(f"User: {words}")
                self._go_on(card, reply)
            return True
        if accepted and self._day_wished and accepted.startswith(ANOTHER_DAY):
            # They said yes to another day, so everything else stays as it is.
            card, self._day_wished = old.model_copy(update={"needed_by": self._day_wished}), None
        else:
            self.count("plan")
            try:
                card = make_plan(self.llm, "\n".join([*self._said, *new]), india_today())
            except (PlanFailed, SpendingRefused):
                return False
        if accepted:
            # A yes to Dubash's own question once turned 40 chairs into a repair.
            card.job, card.item, card.quantity = old.job, old.item, old.quantity
        if kind := refused_order(card.item, words):
            self._say(*refusal(kind))
            return True
        if _same(old, card):
            return False
        card.place = card.place or old.place
        if self._missing(card):
            return False
        if self._makes_no_sense(card):
            self._proposal = f"Is {card.max_price_rupees} rupees really the most you will pay?"
            return True
        self._proposal = None
        try:
            # Before the old job stops, because a refusal must not lose it.
            self.count("talk")
        except HTTPException as refused:
            self._say(str(refused.detail), str(refused.detail))
            return True
        self._cancel(keep_request=True)
        self._said += new
        self._start(card, self.about().get("name"), counted=True)
        if self.state == "working":
            # Say what changed, and not also "I am on it".
            self._chat.pop()
            english, hindi = _changes(old, card)
            self._say(
                f"All right, {english}. I am asking the suppliers again."
                if english
                else "All right, I am asking the suppliers again with that change.",
                f"ठीक है, {hindi}। मैं सप्लायरों से फिर पूछ रही हूँ।"
                if hindi
                else "ठीक है, इस बदलाव के साथ मैं सप्लायरों से फिर पूछ रही हूँ।",
            )
        return True

    def _request(self, words: str, reply: Reply | None = None, going_on: bool = False) -> None:
        if self.state in ("idle", "done") and not going_on:
            self._next = []
        if self.state == "done":
            self._forget_request()
        if self._said and STOP.search(words):
            self._forget_request()
            rest = STOP.sub("", words, count=1).strip(" ,.।")
            if NEEDS.search(rest) and not STOP.search(rest):
                self._request(rest)  # "Leave it. I need two table fans" is a new job.
                return
            more = self._offer_next()
            self._say("All right, I will leave it." + more[0], "ठीक है, रहने देते हैं।" + more[1])
            return
        if card := None if self._again else self._new_job(words, reply):
            self._forget_request()
            if self._refuses(card, words):
                return
            self._said.append(f"User: {words}")
            self._one_at_a_time(card)
            self._go_on(card, reply)
            return
        self.count("plan")
        self._said.append(f"User: {words}")
        try:
            card = make_plan(self.llm, "\n".join(self._said), india_today())
            if self._refuses(card, words):
                return
            if len(self._said) == 1:
                self._one_at_a_time(card)
                words = card.first_words or words
            self._keep_known(words, card)
            self._price_from(words, card)
        except (PlanFailed, SpendingRefused) as problem:
            self._said.pop()
            self._say(str(problem), "मैं समझ नहीं पाई। कृपया फिर से कहिए।")
            return
        if self.task and self._card and not self._again and _same(self._card, card):
            # Nobody could do it on these terms, so asking them all again helps nobody.
            self._said.pop()
            self._say(
                "Nobody could do it for that price. What is the most that you would pay now?",
                "इस दाम पर कोई तैयार नहीं हुआ। अब आप ज़्यादा से ज़्यादा कितना देंगे?",
            )
            return
        self._go_on(card, reply)

    def _keep_known(self, words: str, card: TaskCard) -> None:
        """The model reads the whole request again each time, and sometimes loses a part of it."""
        said = "\n".join(line for line in self._said if line.startswith("User: "))
        numbers = numbers_said(said)
        if card.job == "buy" and card.item and card.quantity != 1:
            if card.quantity not in numbers and one_of(said, card.item, card.item_spoken):
                card.quantity = 1
        if card.max_price_rupees:
            # "Max 25" for a fridge may mean 25,000, but that is a question and not a fact.
            thousands = float(card.max_price_rupees.replace(",", "")) / 1000
            if thousands in numbers and thousands * 1000 not in numbers:
                card.max_price_rupees = format_rupees(round(thousands * 100))
        self._share_total(words, card)
        self._limit_said(words, card)
        old = self._card
        if self._again or self.task or not old or old.item != card.item:
            return
        card.quantity = card.quantity or old.quantity
        card.max_price_rupees = card.max_price_rupees or old.max_price_rupees

    def _named_limit(self, words: str) -> re.Match[str] | None:
        text = with_digits(words)
        return NOT_MORE.search(text) or NAMED_LIMIT.search(text)

    def _limit_said(self, words: str, card: TaskCard) -> None:
        """The model leaves out a price that makes no sense, and the user hears no reason."""
        if card.max_price_rupees or self._doubted or IN_TOTAL.search(words):
            return
        # "Can you get me one for ten rupees?" names a limit too.
        prices = prices_given(words.replace("?", " "))
        if named := self._named_limit(words):
            prices = {rupees_to_paise(named[1])}
        one = card.job == "repair" or card.quantity == 1 or named or FOR_EACH.search(words)
        if each := price_per_unit(words, card.item):
            one, prices = True, {round(each * 100)}
        if dozen := price_of_a_dozen(words):
            one, prices = True, {round(dozen * 100 / 12)}
        if one and len(prices) == 1 and (price := prices.pop()):
            card.max_price_rupees = format_rupees(price)

    def _share_total(self, words: str, card: TaskCard) -> None:
        """ "50 chairs, 25,000 in total" is 500 for each."""
        count, prices = card.quantity or 1, prices_given(words)
        if count == 1 or len(prices) != 1 or not IN_TOTAL.search(words):
            return
        total = prices.pop()
        if total and card.max_price_rupees in (None, format_rupees(total)):
            card.max_price_rupees = format_rupees(total // count)

    def _price_from(self, words: str, card: TaskCard) -> None:
        """ "800 tak" answers the question about the price, also if the model did not see it."""
        if self._doubted:
            _, _, sense, _ = self._doubted
            limit = rupees_to_paise(self._doubted[1])
            if sense is Sense.LOOKS_LIKE_TOTAL and FOR_ALL_TOGETHER.search(words):
                card.max_price_rupees = format_rupees(limit // (card.quantity or 1))
                return
            if prices_given(words) or NO_IDEA.search(words):
                card.max_price_rupees = None  # The new words count, and not the old limit.
        if card.max_price_rupees is not None or not {"price", "job price"} & set(self._lacking):
            return
        prices = {
            price
            for price in prices_given(words)
            # "30" may well answer "how many".
            if price and ("quantity" not in self._lacking or price >= 10_000)
        }
        if named := self._named_limit(words):
            prices = {rupees_to_paise(named[1])}
        if each := price_per_unit(words, card.item):
            prices = {round(each * 100)}
        if dozen := price_of_a_dozen(words):
            prices = {round(dozen * 100 / 12)}
        if len(prices) == 1:
            card.max_price_rupees = format_rupees(prices.pop())
        elif NO_IDEA.search(words):
            self._price_asks = MOST_PRICE_ASKS

    def _go_on(self, card: TaskCard, reply: Reply | None) -> None:
        """Asks for what is missing, or starts."""
        if len(self._said) == 1:
            unsure = card.user_language == "English" and not clearly_english(self._said[0][6:])
            if not (unsure and self.about().get("language")):
                self.remember(language=card.user_language)
        elif self._again and reply:
            self.remember(language=reply.language)
        if self._again and self._repeats:
            self._same_needs(card, self._repeats)
        about = self.about()
        if card.place:
            self.remember(place=card.place)
        else:
            card.place = about.get("place")
        missing = self._missing(card)
        self._card = card
        # The model once asked "how many?" about a repair.
        wrong = reply and card.job == "repair" and HOW_MANY.search(reply.reply)
        if missing and set(missing) <= {"quantity", "place"} and self._makes_no_sense(card):
            # No reason to ask how many, if nobody would sell even one.
            self._doubt(card)
        elif (
            reply and not wrong and (missing == ["item"] or (missing and missing == self._lacking))
        ):
            # Asking the same thing again in the same words sounds like a machine.
            self._said.append(f"Dubash asked: {reply.reply}")
            self._price_asks += bool({"price", "job price"} & set(missing))
            self.state = "asking"
            self._reply(reply)
        elif missing:
            self._ask(missing, card)
        elif self._makes_no_sense(card):
            self._doubt(card)
        else:
            self._start(card, about.get("name"))

    def _same_needs(self, card: TaskCard, job: dict[str, Any]) -> None:
        """ "The same as last time" keeps every must-have, unless they now speak of it."""
        said = " ".join(line for line in self._said if line.startswith("User: "))
        old, new = job.get("needs") or {}, asdict(card.needs)
        for name, topic in (
            ("bill", "bill"),
            ("warranty_months", "warranty"),
            ("asks_warranty", "warranty"),
            ("brand", "brand"),
            ("delivery", "delivery"),
        ):
            if old.get(name) and not new[name] and not re.search(TOPICS[topic], said, re.I):
                new[name] = old[name]
        card.needs = Needs(**new)
        known = {fact.lower() for fact in card.shareable_facts}
        card.shareable_facts += [
            fact for fact in job.get("facts") or [] if fact.lower() not in known
        ]

    def _doubt(self, card: TaskCard) -> None:
        self._said.append("Dubash asked: what is the most that you will really pay")
        self._lacking = ["job price" if card.job == "repair" else "price"]
        self.state = "asking"

    def _makes_no_sense(self, card: TaskCard) -> bool:
        """Asks about a highest price that nobody would sell for, before anybody is called."""
        self._usual = None
        limit = rupees_to_paise(card.max_price_rupees) if card.max_price_rupees else None
        if not limit:
            return False
        repair, count = card.job == "repair", card.quantity or 1
        try:
            known = estimate(
                self.llm, card.job, card.item, count, card.shareable_facts, india_today()
            )
        except Exception as problem:
            # Not knowing the price is no reason to refuse.
            logger.warning("No usual price to compare with: %s", type(problem).__name__)
            return False
        usual = known.paise
        self._usual = usual if known.sure else None
        sense = judge(limit, usual, count, known.cheapest, known.sure)
        if sense is Sense.LOOKS_LIKE_TOTAL and any(
            FOR_EACH.search(line) or price_per_unit(line, card.item)
            for line in self._said
            if line.startswith("User: ")
        ):
            sense = Sense.HIGH  # They said "each".
        before, self._doubted = self._doubted, None
        if sense not in (Sense.HOPELESS, Sense.VERY_LOW, Sense.LOOKS_LIKE_TOTAL, Sense.UNSURE):
            return False
        same = before is not None and before[:2] == (card.item, card.max_price_rupees)
        if same and sense is not Sense.HOPELESS:
            return False  # They were asked, and they meant it.
        meant = meant_thousands(limit, usual) if sense is Sense.HOPELESS else None
        meant_words = format_rupees(meant) if meant else None
        self._doubted = (card.item, card.max_price_rupees, sense, meant_words)
        self._doubted_card = card
        most, about = with_commas(limit), with_commas(roughly(usual))
        unit, every = unit_of(card.item), all_of(count, card.item)
        one = (f"one {unit.one}", f"एक {unit.hindi}") if unit else ("one", "एक")
        named = f"one {unit.one} of {thing_of(card.item)}" if unit else card.item
        spoken = card.item_spoken or card.item
        if sense is Sense.LOOKS_LIKE_TOTAL:
            self._say(
                f"Is ₹{most} for {one[0]}, or for all {every[0]} together?"
                f" {one[0].capitalize()} usually costs about ₹{about}, as a rough guess.",
                f"₹{most} {one[1]} के लिए है, या सब {every[1]} के लिए? मेरे अंदाज़े से"
                f" {one[1]} का दाम आम तौर पर क़रीब ₹{about} होता है।",
            )
        elif sense is Sense.UNSURE:
            self._say(
                f"₹{most} for {one[0]} sounds low to me, but I am not sure. Shall I ask the"
                " suppliers at that price, or would you pay more?",
                f"{one[1]} के ₹{most} मुझे कम लग रहे हैं, पर मुझे पक्का नहीं पता। क्या मैं इसी दाम पर पूछूँ, या आप"
                " कुछ ज़्यादा दे सकते हैं?",
            )
        elif sense is Sense.VERY_LOW:
            self._say(
                f"₹{most} is very low. My rough guess for {thing_of(card.item)} is about"
                f" ₹{about}{per_one(card.item, repair)[0]}. Shall I try anyway, or would you pay"
                " more?",
                f"₹{most} बहुत कम है। मेरे अंदाज़े से {spoken} का दाम क़रीब ₹{about} होता है। क्या मैं"
                " फिर भी कोशिश करूँ, या आप कुछ ज़्यादा दे सकते हैं?",
            )
        elif meant_words:
            self._say(
                f"I called nobody yet. ₹{most} cannot buy {named}, which I guess costs about"
                f" ₹{about}. Did you mean ₹{with_commas(meant)}?",
                f"मैंने अभी किसी को कॉल नहीं किया। ₹{most} में {spoken} नहीं मिलेगा, मेरे अंदाज़े से दाम"
                f" क़रीब ₹{about} है। क्या आपका मतलब ₹{with_commas(meant)} था?",
            )
        else:
            other = (
                ("", "")
                if repair or usual < 2000_00
                else (
                    " I can also look for a used or a cheaper one.",
                    " मैं पुराना या कोई सस्ता भी ढूँढ सकती हूँ।",
                )  # fmt: skip
            )
            self._say(
                f"I called nobody, because nobody will do it for ₹{most}. My rough guess for"
                f" {named} is about ₹{about}. What is the most you would really pay?{other[0]}",
                f"मैंने किसी को कॉल नहीं किया, क्योंकि ₹{most} में यह नहीं हो सकता। मेरे अंदाज़े से"
                f" {spoken} का दाम क़रीब ₹{about} है। आप असल में ज़्यादा से ज़्यादा कितना देंगे?{other[1]}",
            )
        return True

    def _answers_doubt(self, words: str) -> bool:
        """A yes to "did you mean 70,000?" or to "shall I try anyway?"."""
        if not self._doubted or not self._doubted_card or not says_yes(words):
            return False
        _, _, sense, meant = self._doubted
        if sense is Sense.LOOKS_LIKE_TOTAL:
            return False
        card = self._doubted_card
        if meant:
            card = card.model_copy(update={"max_price_rupees": meant})
        self._said.append(f"User: {words}" + (f", at most {meant} rupees" if meant else ""))
        self._go_on(card, None)
        return True

    def _missing(self, card: TaskCard) -> list[str]:
        missing = []
        if not card.item:
            return ["item"]
        if card.size_or_amount:
            missing.append("amount")
        if card.quantity is None and card.job == "buy":
            if self._asked < 2:
                missing.append("quantity")
            else:
                card.quantity = 1
        if card.max_price_rupees is None and self._price_asks < MOST_PRICE_ASKS:
            missing.append("job price" if card.job == "repair" else "price")
        if not card.place and self.search and not self._asked:
            missing.append("place")
        return missing

    def _question(self, name: str) -> tuple[str, str]:
        card = self._card
        if name == "amount" and card and card.size_or_amount:
            number, _, unit = card.size_or_amount.partition(" ")
            many = all_of(number, f"{ANY_UNIT[unit].many} of it")
            return (
                f"is that one {card.size_or_amount} can, or {many[0]} in all",
                f"आपको {many[1]} का एक डिब्बा चाहिए, या कुल {many[1]}",
            )
        if name == "price" and card and card.item and (unit := unit_of(card.item)):
            return (
                f"what is the most you will pay for one {unit.one}",
                f"एक {unit.hindi} के ज़्यादा से ज़्यादा कितने रुपये देंगे",
            )
        return QUESTIONS[name]

    def _ask(self, missing: list[str], card: TaskCard) -> None:
        self._asked += 1
        self._price_asks += bool({"price", "job price"} & set(missing))
        self._lacking = missing
        self.state = "asking"
        english = ", and ".join(self._question(name)[0] for name in missing)
        hindi = ", और ".join(self._question(name)[1] for name in missing)
        last = self._last_limit(card) if {"price", "job price"} & set(missing) else None
        self._say(
            f"{'Sure,' if self._asked == 1 else 'And'} {english}?"
            + (f" Last time your limit was ₹{last}." if last else ""),
            f"{'जी, बताइए,' if self._asked == 1 else 'और'} {hindi}?"
            + (f" पिछली बार आपकी सीमा ₹{last} थी।" if last else ""),
        )
        self._said.append(f"Dubash asked: {english}")

    def _start(self, card: TaskCard, name: str | None, counted: bool = False) -> None:
        if not counted:
            try:
                self.count("talk")
            except Busy as busy:
                if not self._queued:
                    # Three jobs run at once. On the live site they take 1 to 2 minutes then.
                    minutes = 2 * (1 + busy.ahead // 3)
                    self._say(
                        "Several others are using Dubash right now. Your job is in line, and I will"
                        f" start it by myself in about {minutes} minutes or less.",
                        "अभी कई और लोग दुभाष का इस्तेमाल कर रहे हैं। आपका काम कतार में है। मैं उसे क़रीब"
                        f" {minutes} मिनट में या उससे पहले अपने आप शुरू कर दूँगी।",
                    )
                self.state, self._card = "working", card
                self._queued, self._tried_at = (card, name), time.monotonic()
                return
            except HTTPException as refused:
                self._queued = None
                # The request is kept, so "try again" is enough.
                self.state = "asking"
                self._say(str(refused.detail), str(refused.detail))
                return
        # When people wait, three suppliers are enough. The last one is always busy at first.
        asked = PRACTICE[card.job][: 3 if self._queued else None]
        self._queued = None
        needed_by = card.needed_by or india_today() + timedelta(days=USUAL_DAYS)
        task = NewTask(
            # Every practice talk starts in Hindi.
            user_name=name or NOBODY,
            user_language=self.about().get("language", card.user_language),
            job=card.job,
            item=card.item,
            quantity=card.quantity or 1,
            needed_by=needed_by,
            max_price_rupees=card.max_price_rupees and card.max_price_rupees.replace(",", ""),
            needs=card.needs,
            can_offer=card.can_offer,
            shareable_facts=[
                fact
                for fact in card.shareable_facts
                if not mentions_price(fact, rupees_to_paise(card.max_price_rupees))
            ],
            suppliers=[Supplier(name=one, language="Hindi") for one in asked],
        )
        try:
            db = connect(self.database)
            try:
                self.task = add_task(db, task)
            finally:
                db.close()
            self.manager.start_quotes(self.task, "voice" if self.voice else "text")
        except (TaskRefused, NotPossible) as problem:
            self._forget_request()
            self._say(str(problem), str(problem))
            return
        self.state, self._report_at, self._said_waiting = "working", None, False
        self._card = card
        self._said.append("Dubash started to look for offers.")
        asked = any(REAL_SHOPS.search(line) for line in self._said if line.startswith("User: "))
        if self.search_first or asked or self._saved_shops(card):
            self._search_now()
        if self._again:
            each = ("for the job", "पूरे काम के")
            if card.job != "repair":
                each = tuple(one.strip() for one in per_one(card.item))
            wanted = card.item if card.job == "repair" else count_of(task.quantity, card.item)
            most = card.max_price_rupees
            self._say(
                f"The same as last time: {wanted}{most and f', at most ₹{most} {each[0]}' or ''}."
                " I am on it.",
                f"पिछली बार की तरह: {wanted}"
                f"{most and f', {each[1]} ज़्यादा से ज़्यादा ₹{most}' or ''}।"
                " मैं काम पर लग गई हूँ।",
            )
            return
        self._say(*_starting(card, task, self._usual))

    def _saved_shops(self, card: TaskCard) -> list[Any] | None:
        saved = getattr(self.search, "saved", None)
        if not (saved and card.place and card.item):
            return None
        return saved.get(card.item, card.place, card.job == "repair")

    def _search_now(self) -> bool:
        """Starts the search for real shops, if there is a place to look in."""
        card = self._card
        if not (self.search and self.task and card and card.place) or self._still_searching:
            return False
        self._shops, self._search_failed, self._searched = None, False, self.task
        self._found_on = None
        self._searching = threading.Thread(
            target=self._find, args=(self.task, card), name="search", daemon=True
        )
        self._searching.start()
        return True

    def _about_real_shops(self, words: str) -> bool:
        """ "Now find me real shops for this", or the town that Dubash asked for."""
        if self._asks_where:
            self._asks_where = False
            reply = None if says_yes(words) is not None else self._talk(words)
            if reply and reply.place:
                self._card.place = reply.place
                self._look_for_shops()
                return True
        if not REAL_SHOPS.search(words):
            return False
        for found in FOR_WHAT.finditer(words):
            thing = (found[1] or found[2]).strip()
            known = (
                f"{self._card.item} {self._card.item_spoken or ''}".lower() if self._card else ""
            )
            if not THE_SAME.match(thing) and not any(
                word in known for word in thing.lower().split() if len(word) > 3
            ):
                return False  # Shops for another thing are a new job.
        self._look_for_shops()
        return True

    def _look_for_shops(self) -> None:
        open_offer = (
            (" The offer stays open meanwhile.", " ऑफ़र तब तक खुला रहेगा।")
            if self.state == "deciding"
            else ("", "")
        )
        if self._still_searching:
            self._tell_shops = True
            self._say(
                "I am still looking for real shops. I will tell you in a moment.",
                "मैं अभी असली दुकानें ढूँढ रही हूँ। थोड़ी देर में बताऊँगी।",
            )
            return
        if self._shops is not None:
            self._say(*self._shops_told())
            return
        if self._card and not self._card.place:
            self._card.place = self.about().get("place")
        if self.search and self._card and not self._card.place:
            self._say(
                "Where should I look for them? Tell me the area and the town.",
                "मैं कहाँ ढूँढूँ? इलाक़ा और शहर बताइए।",
            )
            self._asks_where = True
            return
        if not self._search_now():
            self._search_failed = True
            self._say(*self._shops_told())
            return
        self._tell_shops = True
        place = self._card.place
        self._say(
            f"I am looking for real shops near {place} now.{open_offer[0]}",
            f"मैं अब {place} के पास असली दुकानें ढूँढ रही हूँ।{open_offer[1]}",
        )

    @property
    def _found_then(self) -> tuple[str, str]:
        if not self._found_on:
            return "", ""
        day = f"{self._found_on.day} {self._found_on:%B}"
        return f" in a search on {day}", f" {in_hindi(day)} की खोज में"

    def _shops_told(self) -> tuple[str, str]:
        """How the search ended. A search that failed has not found that there are none."""
        if self._search_failed or self._shops is None:
            told = (
                "The web search is not working right now, so I could not look for real shops.",
                "वेब खोज अभी काम नहीं कर रही है, इसलिए मैं असली दुकानें नहीं ढूँढ पाई।",
            )
        elif not self._shops:
            place = self._card.place
            told = (
                f"I searched the web, but near {place} I found no real shop with a phone number"
                " that I could check.",
                f"मैंने वेब पर खोजा, पर {place} के पास ऐसी कोई असली दुकान नहीं मिली जिसका फ़ोन नंबर मैं"
                " जाँच सकूँ।",
            )
        else:
            one = self._shops == 1
            told = (
                f"I found {self._shops} real {'shop' if one else 'shops'} for this"
                f"{self._found_then[0]}, and a message"
                " for them is ready. You can check it and send it yourself. I have no prices from"
                " them yet.",
                f"मुझे इसके लिए{self._found_then[1]} {self._shops} असली"
                f" {'दुकान मिली है' if one else 'दुकानें मिली हैं'}, और उनके"
                " लिए संदेश तैयार है। आप उसे देखकर ख़ुद भेज सकते हैं। उनसे अभी कोई दाम नहीं मिला है।",
            )
        if self.state != "deciding":
            return told
        return told[0] + " The offer is still open. Shall I go ahead?", (
            told[1] + " ऑफ़र अभी खुला है। क्या मैं आगे बढ़ूँ?"
        )

    def _is_the_deal(self, question: str) -> bool:
        """Whether a yes to this question is a yes to the offer that waits."""
        if not ABOUT_THE_DEAL.search(question) or MORE_WORK.search(question):
            return False
        offer = self._offer_facts(self._offer)
        if not offer:
            return False
        others = {one["who"] for one in self._steps()} - {offer["supplier"], "shops"}
        if offer["supplier"] not in question and any(name in question for name in others):
            return False
        named = {rupees_to_paise(one) for one in re.findall(r"₹\s*([\d,.]*\d)", question)}
        count = offer["quantity"]
        of_offer = {offer["price_paise"], offer["total_paise"], offer["all_in_total_paise"]}
        return named <= of_offer | {round(offer["all_in_total_paise"] / count)}

    def _find(self, task: str, card: TaskCard) -> None:
        """Real shops, for the user to see. A failure must not stop the bargaining."""
        shops: list[Shop] | None = None
        try:
            found = self._saved_shops(card)
            if found is not None:
                day = self.search.saved.day(card.item, card.place, card.job == "repair")
                self._found_on = day if day != india_today() else None
            else:
                self.count("find")
                found = find_suppliers(
                    self.search, self.llm, card.item, card.place, repair=card.job == "repair"
                )
                if saved := getattr(self.search, "saved", None):
                    saved.keep(card.item, card.place, card.job == "repair", found)
            shops = [
                Shop(name=one.name, phone=one.phone, area=one.area, source=one.source)
                for one in found
            ]
            db = connect(self.database)
            try:
                with transaction(db):
                    add_shops(db, task, shops)
            finally:
                db.close()
        except (SearchFailed, SpendingRefused) as problem:
            logger.info("No shops: %s", problem)
        except Exception:
            logger.exception("The search for shops failed")
        if self.task == task:
            self._search_failed = shops is None
            self._shops = None if shops is None else len(shops)

    # What happens by itself

    def look(self) -> None:
        """Notice what has changed. The window asks for this every second."""
        with self._lock:
            if self._queued:
                if time.monotonic() - self._tried_at > QUEUE_SECONDS:
                    self._start(*self._queued)
                return
            told = self.state in ("asking", "deciding", "done")
            if self.task and self._tell_shops and told and not self._still_searching:
                self._tell_shops = False
                waiting = self._next_offered
                self._say(*self._shops_told())
                self._next_offered = waiting
                return
            if not self.task or self.state not in ("working", "asking", "deciding", "confirming"):
                return
            db = connect(self.database)
            try:
                state = db.execute("SELECT state FROM tasks WHERE id = ?", (self.task,)).fetchone()[
                    "state"
                ]
                report = db.execute(
                    "SELECT created_at FROM reports WHERE task_id = ?", (self.task,)
                ).fetchone()
                waits = self._waits(db)
            finally:
                db.close()
            if state == "Cancelled":
                self._forget_request()
            elif state == "Agreed":
                self._keep_job("agreed, in practice with an AI supplier")
                more = self._offer_next()
                self._say(
                    "It is done. The deal is confirmed."
                    + self._practice[0]
                    + self._next_step[0]
                    + more[0],
                    "हो गया। सौदा पक्का है।" + self._practice[1] + self._next_step[1] + more[1],
                )
                self.state = "done"
            elif state == "Talking":
                if self.state == "deciding":
                    self.state = "working"
                    self._say(
                        "A supplier who was busy has time now. One moment, I am asking the price.",
                        "जो सप्लायर व्यस्त थे, उनके पास अब समय है। एक पल, मैं उनसे दाम पूछ रही हूँ।",
                    )
            elif state in ("AwaitingDealApproval", "NoGoodOffer") and report:
                new = report["created_at"] != self._report_at
                if self.state == "confirming":
                    self._say_changed()
                elif new and waits:
                    self._say_waiting(waits)
                elif new and not self._still_searching:
                    self._tell_result()

    @property
    def _still_searching(self) -> bool:
        alive = self._searching and self._searching.is_alive()
        return bool(alive and self._searched == self.task)

    def _waits(self, db: sqlite3.Connection) -> list[str]:
        """The suppliers who are called back so soon that the result should wait for them."""
        soon = now() + WAIT_FOR_CALL
        return [
            row["name"]
            for row in db.execute(
                "SELECT contacts.id, contacts.name FROM task_contacts"
                " JOIN contacts ON contacts.id = task_contacts.contact_id WHERE task_id = ?",
                (self.task,),
            ).fetchall()
            if (due := next_call(db, self.task, row["id"])) and due < soon
        ]

    def _say_waiting(self, names: list[str]) -> None:
        if self._said_waiting:
            return
        self._said_waiting = True
        self._say(
            f"The others have answered. {' and '.join(names)} asked me to call again, so I am"
            " doing that in a moment. Then you get the result.",
            f"बाकी सबने जवाब दे दिया है। {' और '.join(names)} ने दोबारा बात करने को कहा है, इसलिए मैं"
            " बस एक पल में फिर पूछती हूँ। उसके बाद नतीजा बताऊँगी।",
        )

    def _result(self) -> tuple[str, str, str | None, datetime] | None:
        """The report, its language, the best offer and when it was written."""
        db = connect(self.database)
        try:
            report = db.execute("SELECT * FROM reports WHERE task_id = ?", (self.task,)).fetchone()
            state = db.execute("SELECT state FROM tasks WHERE id = ?", (self.task,)).fetchone()[0]
            if not report or state not in ("AwaitingDealApproval", "NoGoodOffer"):
                return None
            offers = best_offers(db, self.task)
            return (
                report["text"],
                report["language"],
                offers[0]["id"] if offers else None,
                report["created_at"],
            )
        finally:
            db.close()

    @property
    def _practice(self) -> tuple[str, str]:
        """An invented price must never sound like a real shop's."""
        return (
            " This was practice with AI suppliers, so nothing real is ordered.",
            " यह AI सप्लायरों के साथ अभ्यास था, इसलिए असल में कुछ ऑर्डर नहीं हुआ है।",
        )

    @property
    def _next_step(self) -> tuple[str, str]:
        """An agreed practice price buys nothing, so this says how to buy it for real."""
        if self._still_searching:
            self._tell_shops = True
            return (
                " I am looking for real shops for it now.",
                " अब मैं इसके लिए असली दुकानें ढूँढ रही हूँ।",
            )
        if self._search_failed:
            return tuple(f" {one}" for one in self._shops_told())
        if not self._shops:
            return "", ""
        one = self._shops == 1
        return (
            f" To really buy it, I found {self._shops} real {'shop' if one else 'shops'}"
            f"{self._found_then[0]}, and a"
            " message for them is ready. You can check it and send it yourself.",
            f" असल में लेने के लिए मुझे{self._found_then[1]} {self._shops} असली"
            f" {'दुकान मिली है' if one else 'दुकानें मिली हैं'},"
            " और उनके लिए संदेश तैयार है। आप उसे देखकर ख़ुद भेज सकते हैं।",
        )

    def _shops_in_words(self) -> list[str]:
        """Real shops from the web. They have no price here, and nobody contacted them."""
        db = connect(self.database)
        try:
            rows = db.execute(
                "SELECT name, phone, area FROM shops WHERE task_id = ? ORDER BY position",
                (self.task,),
            ).fetchall()
        finally:
            db.close()
        if not rows:
            return []
        found = "; ".join(
            f"{row['name']}{', ' + row['area'] if row['area'] else ''}, phone {row['phone']}"
            for row in rows
        )
        return [
            f"Real shops that you found on the web: {found}. Nobody contacted them, and you have"
            " no price from them. You may give these names and numbers. The page has a ready"
            " message for each one, which the person can send themselves, and a place to paste what"
            " a shop answers. You then compare the real answers there."
        ]

    def _called_back(self) -> bool:
        db = connect(self.database)
        try:
            return bool(
                db.execute(
                    "SELECT 1 FROM conversations WHERE task_id = ? AND kind = 'quote'"
                    " AND improves_offer IS NULL GROUP BY contact_id HAVING COUNT(*) > 1",
                    (self.task,),
                ).fetchone()
            )
        finally:
            db.close()

    def _tell_result(self) -> None:
        text, language, offer, written = self._result()
        if self._wished:
            intro, self._wished = self._after_wish(offer), None
        elif self._called_back():
            intro = {
                "English": "I have called back the AI supplier who was busy. ",
                "Hindi": "जो AI सप्लायर व्यस्त थे, उनसे मैंने फिर बात की। ",
            }
        else:
            three = sum(one["who"] != "shops" for one in self._steps()) == 3
            intro = {
                "English": f"I spoke to {'three' if three else 'four'} AI suppliers. ",
                "Hindi": f"मैंने {'तीन' if three else 'चार'} AI सप्लायरों से बात की। ",
            }
        self._report_at, self._offer = written, offer
        if language not in intro:
            intro[language] = self._translated(intro["English"], language)
        self._speak(intro[language] + text, language, offer=self._offer_facts(offer))
        if offer:
            self.state = "deciding"
        else:
            # The next words, such as "then 750", continue this request.
            self._said.append("Dubash found no offer within that price.")
            self.state = "asking"

    def _translated(self, english: str, language: str) -> str:
        """A few words before the report, or nothing if they cannot be translated."""
        names = [one["who"] for one in self._steps() if one["who"] != "shops"]
        try:
            return self.translator.from_english(english.strip(), language, names) + " "
        except Exception as problem:
            logger.warning("This is left out: %s", type(problem).__name__)
            return ""

    def _say_changed(self) -> None:
        """The deal was not confirmed. The report is old now, so only the best offer is told."""
        db = connect(self.database)
        try:
            offers = best_offers(db, self.task)
            name = (
                offers
                and db.execute(
                    "SELECT name FROM contacts WHERE id = ?", (offers[0]["contact_id"],)
                ).fetchone()["name"]
            )
        finally:
            db.close()
        if not offers:
            self.state = "done"
            self._say(
                "It could not be confirmed, so nothing is ordered.",
                "यह पक्का नहीं हो पाया, इसलिए कुछ भी ऑर्डर नहीं हुआ है।",
            )
            return
        self.state, self._offer = "deciding", offers[0]["id"]
        price = with_commas(offers[0]["price_paise"])
        self._say(
            f"It was not confirmed, so nothing is ordered. The best offer now is from {name}, at"
            f" ₹{price}. Shall I go ahead with that?",
            f"यह पक्का नहीं हुआ, इसलिए कुछ ऑर्डर नहीं हुआ है। अब सबसे अच्छा दाम {name} का है, ₹{price}।"
            " क्या मैं इसे पक्का करूँ?",
        )

    # What Dubash says

    def _say(self, english: str, hindi: str) -> None:
        self._proposal = None
        if self._first:
            english, hindi = self._first[0] + english, self._first[1] + hindi
            self._first = None
        language = self._language
        if language == "Hindi":
            self._speak(hindi, language)
            return
        if language != "English" and self.translator:
            try:
                self._speak(self.translator.from_english(english, language), language)
                return
            except Exception as problem:
                logger.warning("This stays in English: %s", type(problem).__name__)
        self._speak(english, "English")

    def _speak(
        self, text: str, language: str, listen: bool = False, offer: dict[str, Any] | None = None
    ) -> None:
        self.line = Line(self.line.number + 1, text, language, listen)
        self._write_down("dubash", text, language, offer)

    def _offer_facts(self, offer: str | None) -> dict[str, Any] | None:
        """The offer that waits for a yes or no, as data for the window."""
        if not offer:
            return None
        db = connect(self.database)
        try:
            row = db.execute(
                "SELECT contacts.name, price_paise, tasks.quantity, delivery_date, tasks.job,"
                " tasks.item, tasks.user_language, conversation_id"
                " FROM offers JOIN conversations ON conversations.id = offers.conversation_id"
                " JOIN contacts ON contacts.id = conversations.contact_id"
                " JOIN tasks ON tasks.id = conversations.task_id WHERE offers.id = ?",
                (offer,),
            ).fetchone()
            terms = load_terms(db, row["conversation_id"])
        finally:
            db.close()
        count, unit = row["quantity"], unit_of(row["item"])
        hindi = row["user_language"] == "Hindi"
        return {
            # "1 kg" and "10 kg", for a thing that is not sold by the piece.
            "one": all_of(1, row["item"])[hindi] if unit else None,
            "all": all_of(count, row["item"])[hindi] if unit else None,
            "supplier": row["name"],
            "price_paise": row["price_paise"],
            "quantity": count,
            "total_paise": row["price_paise"] * count,
            "all_in_total_paise": terms.all_in(row["price_paise"], count) * count,
            "delivery_date": row["delivery_date"],
            "job": row["job"],
        }

    def _situation(self) -> str:
        """What is going on, for the model that chats. It never reaches the bargaining AI."""
        if not self.task:
            lacking = ", and ".join(self._question(name)[0] for name in self._lacking)
            return {
                "asking": "They want a job done, and you still have to ask:"
                f" {lacking or 'what do you need'}? After you have answered their question, remind"
                " them of that in a few words.",
                "done": "The last job has just ended.",
            }.get(self.state, "No job is going on.")
        db = connect(self.database)
        try:
            task = db.execute("SELECT * FROM tasks WHERE id = ?", (self.task,)).fetchone()
        finally:
            db.close()
        each = per_one(task["item"], task["job"] == "repair")[0].strip() or "for the whole job"
        most = (
            "They named no highest price"
            if task["max_price_paise"] == NO_LIMIT_PAISE
            else f"For at most ₹{with_commas(task['max_price_paise'])} {each}"
        )
        lines = [f"The job: {task['quantity']} x {task['item']}, by {task['needed_by']}. {most}."]
        if usual := task["usual_price_paise"]:
            lines.append(
                f"Your own rough guess of the usual price is ₹{with_commas(usual)}"
                f" {each}. Say that it is a"
                " guess if you use it."
            )
        for step in self._steps():
            if step["who"] == "shops":
                lines.append(
                    "You are searching the web for real shops."
                    if step["state"] == "live"
                    else "The web search for real shops is not working right now. So you do not"
                    " know if there are any. Never say that you found none."
                    if step["state"] == "failed"
                    else "You have not looked for real shops yet. You do it if they ask for them,"
                    " or after their yes to the offer."
                    if step["state"] == "later"
                    else f"Real shops found on the web: {step['state']}."
                )
                continue
            if step["left_out"]:
                lines.append(
                    f"{step['who']}: the person did not want this shop, so you took it out. Do not"
                    " count or list it as an offer."
                )
                continue
            price = f", at ₹{with_commas(step['price_paise'])}" if step["price_paise"] else ""
            terms = f" {step['told']}" if step.get("told") else ""
            if step["price_paise"] and step["day"]:
                terms += f" Day: {spoken_date(date.fromisoformat(step['day']))}."
            lines.append(
                f"{step['who']} (an AI supplier): {STEP_WORDS[step['state']]}{price}.{terms}"
            )
        needs = load_needs_of(task)
        if needs.in_words():
            lines.insert(1, f"They insist on {' and '.join(needs.in_words())}.")
        lines += self._shops_in_words()
        lines.append(
            {
                "working": "You are working on it. The result comes by itself, usually within a"
                " minute. You do one job at a time. If they ask for another, say that it comes"
                " after this one.",
                "asking": "No offer was within their limit. They may raise it, change what they"
                " need, or let it go. If they change something, you ask all suppliers again.",
                "deciding": "You have told them the best offer. You are waiting for THEIR yes or"
                " no, not for a supplier."
                " Nothing is agreed yet. If they want a lower price, you ask the best suppliers"
                " once more. If they want other terms, you ask everybody again.",
                "confirming": "They said yes, and you are confirming it with the supplier now.",
                "done": "It is agreed, in practice with an AI supplier. Nothing real was ordered.",
            }[self.state]
        )
        return "\n".join(lines)

    # What Dubash remembers

    def about(self) -> dict[str, str]:
        return {name: value for name, value in self._profile().items() if name in FACTS}

    def memory(self) -> dict[str, Any]:
        """Everything that is kept about this person. They can read it, and delete it."""
        kept = self._profile()
        return {
            **self.about(),
            "likes": json.loads(kept.get("likes", "[]")),
            "jobs": json.loads(kept.get("jobs", "[]")),
        }

    def _memory_in_words(self) -> str:
        kept = self.memory()
        lines = [
            f"{title}: {kept[name]}"
            for name, title in (("name", "Name"), ("place", "Area"))
            if kept.get(name)
        ]
        lines += [f"- {like}" for like in kept["likes"]]
        lines += [
            f"Earlier job {number}: {job_in_words(job)}"
            for number, job in enumerate(kept["jobs"], 1)
        ]
        return "\n".join(lines) or "Nothing yet. This is the first time that you talk."

    def restore(self, likes: list[str], jobs: list[dict[str, Any]]) -> None:
        """The person's own browser brings back what it kept."""
        self._keep("likes", likes[-MOST_LIKES:])
        self._keep("jobs", jobs[-MOST_JOBS:])

    def start_over(self) -> None:
        """A new conversation. What Dubash knows about the person stays."""
        with self._lock:
            if self.state in ("working", "deciding", "confirming", "asking"):
                self._cancel()
            self._forget_request()
            self._chat, self.line, self._lost = [], Line(self.line.number), []

    def forget(self) -> None:
        with self._lock:
            db = connect(self.database)
            try:
                db.execute("DELETE FROM profile")
            finally:
                db.close()
            self._forgot, self._next = to_text(now()), []
            self._chat = []
            if self._queued or self.state in ("idle", "asking"):
                self._forget_request()  # Nobody who left should hold a place in the line.

    def _keep_likes(self, new: list[str]) -> None:
        likes = self.memory()["likes"]
        known = {like.lower() for like in likes}
        self._keep(
            "likes", [*likes, *(like for like in new if like.lower() not in known)][-MOST_LIKES:]
        )

    def _keep_job(self, ended: str) -> None:
        """Remembers a finished job, with the offer that was on the table."""
        db = connect(self.database)
        try:
            task = db.execute("SELECT * FROM tasks WHERE id = ?", (self.task,)).fetchone()
            offer = db.execute(
                "SELECT price_paise, name FROM offers"
                " JOIN conversations ON conversations.id = offers.conversation_id"
                " JOIN contacts ON contacts.id = conversations.contact_id WHERE offers.id = ?",
                (self._offer,),
            ).fetchone()
        finally:
            db.close()
        job = {
            "item": task["item"],
            "quantity": task["quantity"],
            "job": task["job"],
            "place": self.about().get("place", ""),
            "limit": (self._card.max_price_rupees if self._card else "") or "",
            "best": with_commas(offer["price_paise"]) if offer else "",
            "supplier": offer["name"] if offer else "",
            "day": india_today().isoformat(),
            "ended": ended,
            "needs": json.loads(task["needs"]),
            "facts": json.loads(task["shareable_facts"]),
        }
        self._keep("jobs", [*self.memory()["jobs"], job][-MOST_JOBS:])

    def _last_limit(self, card: TaskCard) -> str | None:
        for job in reversed(self.memory()["jobs"]):
            if job["limit"] and job["item"].lower() == (card.item or "").lower():
                return job["limit"]
        return None

    def _keep(self, name: str, value: Any) -> None:
        db = connect(self.database)
        try:
            db.execute(
                "INSERT OR REPLACE INTO profile VALUES (?, ?)",
                (name, json.dumps(value, ensure_ascii=False)),
            )
        finally:
            db.close()

    def _profile(self) -> dict[str, str]:
        db = connect(self.database)
        try:
            return {row["name"]: row["value"] for row in db.execute("SELECT * FROM profile")}
        finally:
            db.close()

    def remember(self, **facts: str) -> None:
        db = connect(self.database)
        try:
            for name, value in facts.items():
                if value.strip():
                    db.execute(
                        "INSERT OR REPLACE INTO profile VALUES (?, ?)", (name, value.strip()[:80])
                    )
        finally:
            db.close()

    # What the window shows

    def as_json(self) -> dict[str, Any]:
        self.look()
        with self._lock:
            return {
                "born": self.born,
                # The browser keeps it, in case Dubash is restarted.
                "request": self._said or self._lost,
                "state": self.state,
                "say": {
                    "number": self.line.number,
                    "text": self.line.text,
                    "language": LANGUAGES[self.line.language].code,
                    "listen": self.line.listen,
                },
                "task": self.task,
                "steps": self._steps() if self.task else [],
                "chat": self._chat,
                "about": self.about(),
                "memory": self.memory(),
                "forgot": self._forgot,
            }

    def _steps(self) -> list[dict[str, str]]:
        db = connect(self.database)
        try:
            counting = talks_that_count(db, self.task)
            rows = db.execute(
                "SELECT conversations.id, contacts.name, conversations.state,"
                " EXISTS (SELECT 1 FROM left_out WHERE left_out.task_id = conversations.task_id"
                " AND left_out.contact_id = conversations.contact_id) AS left_out,"
                " (SELECT delivery_date FROM offers WHERE conversation_id = conversations.id"
                " AND valid = 1) AS day,"
                " conversations.outcome,"
                " (SELECT price_paise FROM offers WHERE conversation_id = conversations.id"
                " AND valid = 1) AS price FROM conversations"
                " JOIN contacts ON contacts.id = conversations.contact_id"
                " WHERE task_id = ? AND kind = 'quote' ORDER BY conversations.rowid",
                (self.task,),
            ).fetchall()
            first = {row["name"]: number for number, row in reversed(list(enumerate(rows)))}
            again = {row["name"] for row in rows if row["state"] == "live"}
            # A shop that is called again keeps its place.
            rows = sorted(
                (row for row in rows if row["id"] in counting), key=lambda row: first[row["name"]]
            )
            terms = {row["id"]: load_terms(db, row["id"]) for row in rows}
            task = db.execute("SELECT * FROM tasks WHERE id = ?", (self.task,)).fetchone()
        finally:
            db.close()
        needs = load_needs_of(task)
        steps = [
            {
                "who": row["name"],
                "state": "live" if row["name"] in again else (row["outcome"] or "ended"),
                "price_paise": row["price"],
                "all_in_paise": row["price"]
                and terms[row["id"]].all_in(row["price"], task["quantity"]),
                "terms": asdict(terms[row["id"]]),
                "missing": terms[row["id"]].problems(needs) if row["price"] else [],
                # The same in words, with what was never said, for the model that chats.
                "told": terms[row["id"]].told() if row["price"] else "",
                "day": row["day"],
                "left_out": bool(row["left_out"]),
            }
            for row in rows
        ]
        if self._still_searching:
            steps.insert(0, {"who": "shops", "state": "live", "price_paise": None})
        elif self._shops is not None:
            steps.insert(0, {"who": "shops", "state": str(self._shops), "price_paise": None})
        elif self._search_failed:
            steps.insert(0, {"who": "shops", "state": "failed", "price_paise": None})
        elif not self.search_first:
            steps.insert(0, {"who": "shops", "state": "later", "price_paise": None})
        return steps


def make_assistant(
    settings: Settings,
    manager: ConversationManager,
    llm: Any,
    search: Any,
    speech: Any,
    translator: Any,
) -> Assistant:
    return Assistant(
        manager,
        settings.database_path,
        llm,
        search=search,
        speech=speech,
        translator=translator,
        voice=settings.live_voice_enabled,
        search_first=not settings.public_demo,
    )
