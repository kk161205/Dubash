"""Endpoints that the Dubash agent calls during a conversation.

The agent sends what it heard, which can be wrong or badly formed. An unclear value
is treated as missing, so the agent asks again instead of guessing.
"""

import hashlib
import hmac
import json
import re
import sqlite3
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from ..clock import india_today, now, to_text
from ..config import Settings
from ..conversations.guards import safe_reaction, without_made_up_terms
from ..conversations.notice import missed_notice
from ..conversations.small_talk import (
    NO_NAMES,
    NO_OTHER_PRICE,
    STILL_ASKING,
    WHICH_SHOP,
    asks_elsewhere,
    only_what_is_true,
)
from ..conversations.store import language_in_talk, language_of
from ..db import new_id, transaction
from ..desk.approvals import ApprovalRefused, check_open, confirm_terms
from ..desk.brief import NOBODY, build_brief
from ..desk.confirming import (
    Approved,
    adds_a_cost,
    agrees_to_all,
    answer_to_read_out,
    load_approved,
    names_another_price,
    read_out,
)
from ..desk.follow_ups import plan_follow_up
from ..desk.offers import SENTENCES, DeskReply, record_offer, wants_rival
from ..desk.rules import Move, Offer
from ..desk.terms import Terms, load_terms
from ..money import rupees_to_paise
from ..numbers import with_digits
from .deps import Config, Database

# Without a call length, only a request repeated this quickly counts as the same one.
REPEAT_SECONDS = 10
# Requests this close together come from the same turn of the agent.
ONE_TURN_SECONDS = 2
MAX_QUANTITY = 1_000_000
OUTCOMES = {"offer", "no_offer", "busy", "human", "recording_refused"}

Reply = dict[str, Any]


def conversation_token(config: Settings, conversation_id: str) -> str:
    """Opens the tools for one conversation only. The secret itself never leaves the server."""
    if config.tool_shared_secret is None:
        raise ValueError("Set TOOL_SHARED_SECRET in .env first.")
    secret = config.tool_shared_secret.get_secret_value().encode()
    return hmac.new(secret, conversation_id.encode(), hashlib.sha256).hexdigest()


async def check_token(
    request: Request, config: Config, x_dubash_token: Annotated[str, Header()] = ""
) -> None:
    try:
        conversation_id = str((await request.json())["conversation_id"])
        expected = conversation_token(config, conversation_id)
    except (ValueError, KeyError, TypeError):
        expected = ""
    if not expected or not hmac.compare_digest(x_dubash_token.encode(), expected.encode()):
        raise HTTPException(401, "Not allowed.")


router = APIRouter(prefix="/tools", dependencies=[Depends(check_token)])


class ToolRequest(BaseModel):
    conversation_id: str = Field(max_length=100)
    # Sarvam's own count of seconds. It separates a repeat from a new sentence.
    call_length: Any = None


class RecordOffer(ToolRequest):
    price_rupees: Any = None
    quantity: Any = None
    delivery_date: Any = None
    confirmed: Any = False
    final: Any = False
    # What the price includes. An empty value means that nobody said it.
    gst: Any = None
    gst_percent: Any = None
    gst_bill: Any = None
    delivery: Any = None
    delivery_rupees: Any = None
    delivery_percent: Any = None
    warranty_months: Any = None
    brand: Any = None
    original_words: str | None = Field(default=None, max_length=2000)
    # Text talks only: what the supplier said before that.
    earlier_words: list[str] = Field(default=[], max_length=200)
    # Text talks only: the agent's own first words, before the desk's question.
    reaction: str | None = Field(default=None, max_length=600)
    # The language of the supplier's latest words. "₹720" alone does not show it.
    language: str | None = Field(default=None, max_length=30)
    # Sarvam's own record of the conversation so far.
    transcript: Any = None


class SaveBestTime(ToolRequest):
    time: str = Field(min_length=1, max_length=200)


class RequestHuman(ToolRequest):
    reason: str = Field(min_length=1, max_length=500)


class FinishConversation(ToolRequest):
    outcome: str


class ConfirmTerms(ToolRequest):
    price_rupees: Any = None
    quantity: Any = None
    delivery_date: Any = None
    # Text talks only: who said what so far, as code heard it.
    turns: list[tuple[str, str]] | None = Field(default=None, max_length=200)


def read_quantity(value: Any) -> int | None:
    text = str(value).strip().removesuffix(".0")
    if isinstance(value, bool) or not (text.isascii() and text.isdigit()) or len(text) > 7:
        return None
    return int(text) if 0 < int(text) <= MAX_QUANTITY else None


def read_date(value: Any) -> date | None:
    """People say "30 December", so the agent guesses the year. The next such day is meant."""
    today = india_today()
    try:
        said = date.fromisoformat(str(value).strip()).replace(year=today.year)
        return said if said >= today else said.replace(year=today.year + 1)
    except ValueError:
        return None


def read_yes(value: Any) -> bool:
    """Only a clear yes counts."""
    return value is True or str(value).strip().lower() == "true"


# "A well-known company" is no brand that anyone could check.
NO_NAME = re.compile(
    r"(?:(?:a|an|the|any|some|very|good|best|well|known|famous|reputed|big|branded|brand|company|acch?[ai]"
    r"|achh?[ai]|badi|अच्छी|अच्छा|बड़ी|जानी|मानी|मशहूर|नामी|ब्रांडेड|ब्रांड|कंपनी)[\s-]*)+",
    re.IGNORECASE,
)


def read_terms(body: RecordOffer) -> Terms:
    """What the agent heard about the terms. The desk checks it against the supplier's words."""

    def one_of(value: Any, *allowed: str) -> str | None:
        text = str(value).strip().lower()
        return text if text in allowed else None

    def number(value: Any, most: float) -> float | None:
        try:
            found = float(str(value).strip().removesuffix("%"))
        except ValueError:
            return None
        return found if 0 < found <= most else None

    bill = one_of(body.gst_bill, "yes", "no")
    months = str(body.warranty_months).strip().removesuffix(".0")
    brand = str(body.brand or "").strip()[:60]
    return Terms(
        gst=one_of(body.gst, "included", "extra"),
        gst_percent=number(body.gst_percent, 50),
        bill=None if bill is None else bill == "yes",
        delivery=one_of(body.delivery, "included", "extra", "none"),
        delivery_paise=rupees_to_paise(number(body.delivery_rupees, 10_000_000)),
        delivery_percent=number(body.delivery_percent, 100),
        warranty_months=int(months) if months.isascii() and months.isdigit() else None,
        brand=None if NO_NAME.fullmatch(brand) else brand or None,
    )


def supplier_words(transcript: Any) -> str | None:
    """The supplier's latest words. The agent's own memory of them can be wrong."""
    spoken = all_supplier_words(transcript)
    return spoken[-1] if spoken else None


def all_supplier_words(transcript: Any) -> list[str]:
    if isinstance(transcript, str):
        try:
            transcript = json.loads(transcript)
        except json.JSONDecodeError:
            transcript = [
                {"role": role, "text": text}
                for role, colon, text in (line.partition(":") for line in transcript.splitlines())
                if colon
            ]
    if not isinstance(transcript, list):
        return []
    words = [
        turn.get("text") or turn.get("content")
        for turn in transcript
        if isinstance(turn, dict) and str(turn.get("role")).strip().lower() == "user"
    ]
    if words and not (isinstance(words[-1], str) and words[-1].strip()):
        return []  # The latest words are not readable, and older ones must not stand in for them.
    return [one.strip() for one in words if isinstance(one, str) and one.strip()]


def in_their_language(say: object, words: str, language: str | None = None) -> object:
    """The agent keeps to its first language unless it is told each time, first and last.

    One or two borrowed words, such as "OK", or only a number do not change the language.
    """
    language = language or language_of(words)
    if len(re.findall(r"[^\W\d_][\w\u0900-\u0963]*", words)) < (3 if language == "English" else 2):
        return say
    only = " Use no Hindi words, not even ji or a Hindi goodbye." if language == "English" else ""
    return (
        f"Answer in {language}. {say}"
        f" They spoke {language}, so your next words are {language}.{only}"
    )


# Hindi that the model gets wrong when it translates by itself.
HINDI_LINES = {
    Move.DECLINE: "आपके समय के लिए धन्यवाद। इस बार बात नहीं बन पाएगी। नमस्ते।",
}
# A supplier can cut in before the greeting has said this. The model believes that it was said.
NOTICE_FIRST = {
    "Hindi": "मैं दुभाष, AI असिस्टेंट हूँ, और यह कॉल रिकॉर्ड हो रही है।",
    "English": "I am Dubash, an AI assistant, and this call is recorded.",
}
ASKS_BUDGET = re.compile(
    r"\bbudget\b|\bbajat\b|बजट|\b(?:most|maximum|max|highest)\b[^.?!]*\b(?:pay|spend|go)\b"
    r"|कितना (?:दे|खर्च)",
    re.IGNORECASE,
)
# "Will you pay today?" is no question about the budget.
ASKS_PAYMENT = re.compile(
    r"\b(?:will|can|would|do) (?:you|they|he|she) (?:\w+ )?pay\b|\bhow (?:will|do|would) \w+ pay\b"
    r"|\b(?:payment|paisa|paise|advance)\b[^.?!।]*(?:kaise|kab|mode|how|when|today|aaj|doge|denge"
    r"|milega|de sakte|cash|upi|online)[^.?!।]*\?"
    r"|(?:पेमेंट|पैसे|पैसा|एडवांस|भुगतान)[^.?!।]*(?:कैसे|कब|आज|दोगे|देंगे|मिलेगा|दे सकते|कैश)[^.?!।]*\?"
    r"|\b(?:aaj|abhi) (?:payment|paise|paisa)[^.?!।]*\?",
    re.IGNORECASE,
)
PAYMENT_LATER = {
    "Hindi": "जी, पेमेंट कैसे और कब होगा, यह {buyer} तय करेंगे।",
    "English": "How and when to pay is for {buyer} to decide.",
}
# "Shaam ko dukaan pe aa jana." An AI cannot come.
ASKS_TO_COME = re.compile(
    r"\b(?:aa ?jana|aa ?jao|aa ?jaiye|aa ?jaiyega|aake dekh\w*)\b"
    r"|\b(?:shop|dukaan|dukan|godown|showroom) (?:pe|par|mein|me) (?:aa|aana)\w*"
    r"|\b(?:come|drop|stop) (?:over |down )?(?:to|by|at) (?:the|our|my) (?:shop|store|showroom)\b"
    r"|\bvisit (?:us|the shop|our)\b|\bcome (?:here|and see|in the evening|tomorrow)\b"
    r"|(?<![\u0900-\u0963])आ (?:जाना|जाओ|जाइए|जाइएगा)|आकर देख|(?:दुकान|गोदाम|शोरूम) (?:पर|पे|में) आ"
    r"|(?:baje|बजे|shaam ko|शाम को|kal|कल) (?:aana|आना)(?! (?:pad|hog|पड़|होग))",
    re.IGNORECASE,
)
CANNOT_COME = {
    "Hindi": "जी, मैं AI हूँ, इसलिए ख़ुद नहीं आ सकती। यह बात मैं {buyer} को बता दूँगी।",
    "English": "I am an AI, so I cannot come myself, but I will tell {buyer}.",
}
WANTS_YES = re.compile(
    r"\b(?:confirm (?:the|this|your|my|now|it)|say yes|place the order|book (?:it|the)|finali[sz]e"
    r"|lock it in|close (?:this|it|the deal)|the deal(?: i|')s off"
    r"|deal\b[^.?!]*\?|do we have a deal)|(?:ऑर्डर|डील|सौदा|order|deal)[^.?!।]*"
    r"(?:पक्का|पक्की|कन्फर्म|फाइनल|confirm|final)[^.?!।]*(?:\?|कर|समझ)",
    re.IGNORECASE,
)


# "ठीक है, आगे?" and "OK, then?" ask for nothing. They wait for the next line.
WHAT_ELSE = re.compile(
    r"\W*(?:(?:ok|okay|fine|theek hai|haan|ji|ठीक है|हाँ|हां|जी|अच्छा|और)\W+)*"
    r"(?:then|and then|next|what else|go on|aage|phir|aur kya|aur|आगे|फिर|और क्या|और|बोलिए|बताइए)\W*",
    re.IGNORECASE,
)


def notice_first(
    db: sqlite3.Connection, conversation: sqlite3.Row, say: object, words: str
) -> object:
    if not missed_notice(db, conversation["id"]):
        return say
    notice = NOTICE_FIRST.get(language_of(words), NOTICE_FIRST["English"])
    return (
        "The supplier spoke over your greeting and did not hear the notice. Your next words"
        f" must be exactly: {notice} Then: {say}"
    )


def answer_first(say: object, words: str, user_name: str) -> object:
    """The next move must not make the agent ignore what the supplier asked."""
    if ASKS_BUDGET.search(words):
        first = "First say kindly that you cannot share a budget."
    elif ASKS_PAYMENT.search(words):
        first = f"First say that {user_name} will decide how and when to pay."
    elif ASKS_TO_COME.search(words):
        first = f"First say that you are an AI and cannot come, and that you will tell {user_name}."
    elif WANTS_YES.search(words):
        first = f"First say that nothing is ordered yet, and {user_name} will decide."
    elif any(
        # "Shall I make it 700?" is an offer. A yes to it would sound like a deal.
        clause.endswith("?") and not re.search(r"₹|\d{3}", with_digits(clause))
        for clause in SENTENCES.findall(words)
    ):
        first = (
            "They asked something. Answer that first in a few words. If you were not told the"
            f" answer, say that you will ask {user_name}."
        )
    else:
        return say
    return f"{first} Then: {say}"


def answer_once(
    db: sqlite3.Connection,
    tool: str,
    body: ToolRequest,
    act: Callable[[sqlite3.Row], Reply],
) -> Reply:
    """Run `act` in one transaction, and give a repeated request its first reply."""
    content = json.dumps([tool, body.model_dump()], sort_keys=True, default=str)
    key = hashlib.sha256(content.encode()).hexdigest()
    moment = now()
    since = moment - timedelta(seconds=REPEAT_SECONDS) if body.call_length is None else None
    with transaction(db):
        repeat = db.execute(
            "SELECT reply FROM tool_requests WHERE request_key = ? AND created_at >= ?"
            " ORDER BY id DESC LIMIT 1",
            (key, to_text(since) if since else ""),
        ).fetchone()
        if repeat:
            return json.loads(repeat["reply"])
        conversation = db.execute(
            "SELECT * FROM conversations WHERE id = ? AND state = 'live'", (body.conversation_id,)
        ).fetchone()
        if conversation is None:
            raise HTTPException(409, "This conversation is not open.")
        reply = act(conversation)
        db.execute(
            "INSERT INTO tool_requests (request_key, conversation_id, tool, reply, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (key, conversation["id"], tool, json.dumps(reply), to_text(moment)),
        )
        return reply


def only_when_quoting(conversation: sqlite3.Row) -> None:
    if conversation["kind"] != "quote":
        raise HTTPException(409, "This tool is not available in this conversation.")


HOLD_HINDI = (
    "बहुत धन्यवाद जी। मैं {buyer} को बताकर आपसे फिर बात करूँगी। नमस्ते।",
    "ठीक है जी, मैं यही {buyer} को बता देती हूँ और फिर आपसे बात करूँगी। धन्यवाद, नमस्ते।",
    "जी, समझ गई। {buyer} से पूछकर मैं आपको बताऊँगी। आपके समय के लिए धन्यवाद, नमस्ते।",
)
DECIDES_HINDI = (
    "आपके समय के लिए धन्यवाद। मैं {buyer} को बता दूँगी, फ़ैसला उनका रहेगा। नमस्ते।",
    "ठीक है जी, मैं {buyer} को आपका दाम बता दूँगी, आगे वे तय करेंगे। धन्यवाद, नमस्ते।",
    "जी, समझ गई। मैं यह {buyer} तक पहुँचा दूँगी, फ़ैसला वही करेंगे। धन्यवाद, नमस्ते।",
)
HOLD_ENGLISH = (
    "Thank you so much. I will tell {buyer} and come back to you. Goodbye.",
    "All right, I will pass this on to {buyer} and get back to you. Thank you, goodbye.",
    "Got it. Let me check with {buyer} and come back to you. Thanks for your time, goodbye.",
)
DECIDES_ENGLISH = (
    "Thank you for your time. I will tell {buyer}, who will decide. Goodbye.",
    "All right, I will pass your price on to {buyer}, who will decide. Thank you, goodbye.",
    "Got it. I will tell {buyer} what you said, and the decision is theirs. Thanks, goodbye.",
)


def pick(lines: tuple[str, ...], words: str) -> str:
    """One of the lines. The same words always get the same line, so tests can be repeated."""
    return lines[sum(map(ord, words)) % len(lines)]


NO_BUDGET = {"Hindi": "जी, बजट तो मैं नहीं बता सकती।", "English": "I cannot share a budget."}
NOTHING_ORDERED = {
    "Hindi": "जी, अभी कुछ ऑर्डर नहीं हुआ है, फ़ैसला {buyer} करेंगे।",
    "English": "Nothing is ordered yet, and {buyer} will decide.",
}


def ready_words(
    answer: DeskReply,
    words: str,
    name: str,
    asked: bool,
    reaction: str | None,
    language: str | None = None,
    others: bool = False,
) -> str | None:
    """Dubash's own reaction and the desk's sentence, or None if the model has to say it."""
    language = language or language_of(words)
    line = ready_line(answer, words, name, language)
    if not line:
        return None
    goodbye = answer.move in (Move.HOLD, Move.DECLINE)
    first = safe_reaction(reaction, language)
    if others and not goodbye and WHICH_SHOP.search(words):
        # The model once said "I have no other price", just after it had told one.
        return f"{NO_NAMES[language]} {line.removeprefix('जी, ')}"
    if others and wants_rival(words) and answer.move is not Move.MENTION_RIVAL and not goodbye:
        # "If you have a better price, tell me." There is none, or it was told already.
        return f"{STILL_ASKING[language]} {line.removeprefix('जी, ')}"
    if asked:
        if asks_elsewhere(words) and answer.move is not Move.MENTION_RIVAL:
            if goodbye:
                return line
            first = (STILL_ASKING if others else NO_OTHER_PRICE)[language]
        elif ASKS_BUDGET.search(words):
            first = NO_BUDGET[language]
        elif ASKS_PAYMENT.search(words) or ASKS_TO_COME.search(words):
            if goodbye:
                return line
            said = PAYMENT_LATER if ASKS_PAYMENT.search(words) else CANNOT_COME
            first = said[language].format(buyer=_buyer(name, language))
        elif WANTS_YES.search(words):
            if goodbye:
                return line  # It says that the buyer decides.
            first = NOTHING_ORDERED[language].format(buyer=_buyer(name, language))
        elif not first:
            return None  # Their question needs an answer.
    elif goodbye or answer.move is Move.REPEAT_BACK:
        first = None
    if not first:
        return line
    return f"{first} {line.removeprefix('जी, ')}"


def _buyer(name: str, language: str) -> str:
    if language == "Hindi":
        return "मेरे ग्राहक" if name == NOBODY else f"{name} जी"
    return "my customer" if name == NOBODY else name


def ready_line(answer: DeskReply, words: str, name: str, language: str) -> str | None:
    """The whole next sentence, for the moves that sound the same in every talk."""
    move = answer.move
    if language not in ("Hindi", "English"):
        return None
    if language == "Hindi":
        buyer = "अपने ग्राहक" if name == NOBODY else f"{name} जी"
        if move is Move.HOLD:
            return pick(HOLD_HINDI, words).format(buyer=buyer)
        if move is Move.DECLINE and "will decide" in answer.say:
            return pick(DECIDES_HINDI, words).format(buyer=buyer)
        return answer.hindi or HINDI_LINES.get(move)
    buyer = "my customer" if name == NOBODY else name
    if move is Move.HOLD:
        return pick(HOLD_ENGLISH, words).format(buyer=buyer)
    if move is Move.DECLINE:
        if "will decide" in answer.say:
            return pick(DECIDES_ENGLISH, words).format(buyer=buyer)
        return "Thank you for your time. It will not work out this time. Goodbye."
    return answer.english


@router.post("/record_offer")
def record(body: RecordOffer, db: Database) -> Reply:
    spoken = all_supplier_words(body.transcript)
    words = spoken[-1] if spoken else body.original_words
    earlier = spoken[:-1] or body.earlier_words
    language = body.language or language_in_talk(words or "", earlier)

    def act(conversation: sqlite3.Row) -> Reply:
        only_when_quoting(conversation)
        heard = Offer(
            price_paise=rupees_to_paise(body.price_rupees),
            quantity=read_quantity(body.quantity),
            delivery_date=read_date(body.delivery_date),
            confirmed=read_yes(body.confirmed),
            final=read_yes(body.final),
        )
        answer = record_offer(db, conversation, heard, words, read_terms(body), earlier)
        reply = answer.as_json()
        if words:
            name = db.execute(
                "SELECT user_name FROM tasks WHERE id = ?", (conversation["task_id"],)
            ).fetchone()["user_name"]
            user = "your customer" if name == NOBODY else name
            asked = answer_first(reply["say"], words, user) != reply["say"]
            asked = asked and not WHAT_ELSE.fullmatch(words)
            missed = missed_notice(db, conversation["id"])
            if conversation["session_type"] == "text" and not missed:
                # Nothing is left to choose, so text talks need no second answer from the model.
                others = db.execute(
                    "SELECT COUNT(*) FROM task_contacts WHERE task_id = ?",
                    (conversation["task_id"],),
                ).fetchone()[0]
                said = only_what_is_true(
                    without_made_up_terms(body.reaction or "", load_terms(db, conversation["id"])),
                    words,
                    None if name == NOBODY else name,
                    build_brief(db, conversation["id"]).shareable_facts,
                    others=others > 1,
                    rival_told=conversation["lowest_rival_told"] is not None,
                )
                told = conversation["lowest_rival_told"] is not None
                ready = ready_words(answer, words, name, asked, said, language, told or others > 1)
                if ready:
                    return {**reply, "ready": ready}
                # For a model that does not follow: the desk's sentence without an answer.
                reply["line"] = ready_line(answer, words, name, language or language_of(words))
            if reply["move"] != Move.DECLINE:
                reply["say"] = answer_first(reply["say"], words, user)
            if reply["move"] == Move.DECLINE and "will decide" in reply["say"]:
                buyer = "अपने ग्राहक" if name == NOBODY else f"{name} जी"
                line = f"आपके समय के लिए धन्यवाद। मैं {buyer} को बता दूँगी, फ़ैसला उनका रहेगा। नमस्ते।"
            else:
                line = answer.hindi or HINDI_LINES.get(reply["move"])
            if language == "Hindi" and line:
                reply["say"] += f" Say it like this: {line}"
            reply["say"] = notice_first(db, conversation, reply["say"], words)
            reply["say"] = in_their_language(reply["say"], words, language)
            if name == NOBODY and language == "English":
                reply["say"] += ' If you speak of the buyer, say "my customer".'
        return reply

    return answer_once(db, "record_offer", body, act)


# "Later" or "when it is less crowded" is not a time that anyone could call at.
SAYS_WHEN = re.compile(
    r"\d|\b(?:tomorrow|morning|noon|afternoon|evening|tonight|week|month|hours?|minutes?"
    r"|kal|parson|subah|dopahar|shaam|\w+day)\b"
    r"|(?<![\u0900-\u0963])कल|परसों|सुबह|दोपहर|(?<![\u0900-\u0963])शाम|(?<![\u0900-\u0963])रात|बजे|घंटे|मिनट|हफ|महीने|वार(?![\u0900-\u097f])",
    re.IGNORECASE,
)


@router.post("/save_best_time")
def save_best_time(body: SaveBestTime, db: Database) -> Reply:
    def act(conversation: sqlite3.Row) -> Reply:
        if not SAYS_WHEN.search(body.time):
            return {
                "status": "NOT_SAVED",
                "at": call_seconds(body),
                "say": "That is not a day or a time. If you have not asked yet, ask once which day"
                " or time suits them, and wait for the answer. If you have asked, say goodbye and"
                ' call finish_conversation with "busy".',
            }
        db.execute(
            "UPDATE contacts SET best_time = ? WHERE id = ?",
            (body.time, conversation["contact_id"]),
        )
        if conversation["kind"] == "quote":
            plan_follow_up(db, conversation, body.time)
        return {"status": "SAVED"}

    return answer_once(db, "save_best_time", body, act)


@router.post("/request_human")
def request_human(body: RequestHuman, db: Database) -> Reply:
    def act(conversation: sqlite3.Row) -> Reply:
        db.execute(
            "INSERT INTO human_requests (id, conversation_id, reason) VALUES (?, ?, ?)",
            (new_id("human"), conversation["id"], body.reason),
        )
        return {"status": "SAVED"}

    return answer_once(db, "request_human", body, act)


def forget_conversation(
    db: sqlite3.Connection, conversation: sqlite3.Row, config: Settings
) -> None:
    """Recording was refused, so keep only the fact that it was."""
    for table in (
        "desk_moves",
        "offers",
        "turns",
        "human_requests",
        "tool_requests",
        "missed_notices",
    ):
        db.execute(
            f"DELETE FROM {table} WHERE conversation_id = ?",  # noqa: S608 (fixed names)
            (conversation["id"],),
        )
    db.execute("UPDATE conversations SET recording_path = NULL WHERE id = ?", (conversation["id"],))
    if conversation["recording_path"]:
        audio = (config.data_path / Path(conversation["recording_path"])).resolve()
        if audio.is_relative_to(config.data_path.resolve()):
            audio.unlink(missing_ok=True)


def has_deal(db: sqlite3.Connection, conversation: sqlite3.Row) -> bool:
    """The agent may say that there is an offer. The database knows."""
    if conversation["kind"] == "confirm":
        query = "SELECT 1 FROM approvals WHERE id = ? AND result = 'MATCH'"
        return db.execute(query, (conversation["approval_id"],)).fetchone() is not None
    query = "SELECT 1 FROM offers WHERE conversation_id = ? AND valid = 1 AND confirmed = 1"
    return db.execute(query, (conversation["id"],)).fetchone() is not None


def call_seconds(body: ToolRequest) -> float | None:
    try:
        return float(body.call_length)
    except (TypeError, ValueError):
        return None


def asks_and_leaves(
    db: sqlite3.Connection, conversation: sqlite3.Row, body: FinishConversation
) -> bool:
    """The agent sometimes asks when to call again and hangs up in the same breath."""
    seconds = call_seconds(body)
    if conversation["kind"] != "quote" or seconds is None:
        return False
    replies = [
        json.loads(row["reply"])
        for row in db.execute(
            "SELECT reply FROM tool_requests WHERE conversation_id = ?"
            " AND tool IN ('save_best_time', 'finish_conversation')",
            (conversation["id"],),
        )
    ]
    if any(reply.get("status") == "SAVED" for reply in replies):
        return False
    told = [reply["at"] for reply in replies if reply.get("status") in ("WAIT", "NOT_SAVED")]
    # Once is enough. After that the supplier has had time to answer.
    return not any(at is not None and seconds > at + ONE_TURN_SECONDS for at in told)


def gives_up_early(db: sqlite3.Connection, conversation: sqlite3.Row) -> bool:
    """From a practice talk: "we do not match other shops", and Dubash said goodbye without ever
    asking for less. It is stopped once. Voice talks are left alone, because they cannot wait."""
    last = db.execute(
        "SELECT offer_id, move FROM desk_moves WHERE conversation_id = ?"
        " ORDER BY rowid DESC LIMIT 1",
        (conversation["id"],),
    ).fetchone()
    if (
        conversation["session_type"] != "text"
        or conversation["price_asks"]
        or conversation["impatient_after"] is not None
        or last is None
        or last["move"] != Move.MENTION_RIVAL
    ):
        return False
    db.execute(
        "INSERT INTO desk_moves VALUES (?, ?, ?, 'KEPT_OPEN', NULL, ?)",
        (new_id("move"), conversation["id"], last["offer_id"], to_text(now())),
    )
    return True


@router.post("/finish_conversation")
def finish_conversation(body: FinishConversation, db: Database, config: Config) -> Reply:
    if body.outcome not in OUTCOMES:
        raise HTTPException(422, f"outcome must be one of: {', '.join(sorted(OUTCOMES))}.")

    def act(conversation: sqlite3.Row) -> Reply:
        outcome = body.outcome
        if outcome == "busy" and asks_and_leaves(db, conversation, body):
            return {
                "status": "WAIT",
                "at": call_seconds(body),
                "say": "The call is still open, because you have no time to call again yet. Ask"
                " only which day or time suits them, then wait for the answer. If they do not"
                " know, say goodbye and call finish_conversation again.",
            }
        if outcome == "no_offer" and gives_up_early(db, conversation):
            return {
                "status": "WAIT",
                "say": "They only said that they do not match others. Call record_offer now with"
                " their latest words, and then do what it says.",
            }
        if outcome == "recording_refused":
            forget_conversation(db, conversation, config)
        if outcome == "offer" and not has_deal(db, conversation):
            outcome = "no_offer"
        db.execute(
            "UPDATE conversations SET state = 'finished', outcome = ?, ended_at = ? WHERE id = ?",
            (outcome, to_text(now()), conversation["id"]),
        )
        # A confirming conversation that ended without an answer returns to the user.
        if conversation["kind"] == "confirm":
            db.execute(
                "UPDATE tasks SET state = 'AwaitingDealApproval'"
                " WHERE id = ? AND state = 'Confirming'",
                (conversation["task_id"],),
            )
        return {"status": "OK"}

    return answer_once(db, "finish_conversation", body, act)


MOST_READ_OUTS = 3
NOT_CLEAR = "Say you must check this first and will come back. Do not agree to anything."


def _before_confirming(
    db: sqlite3.Connection,
    conversation: sqlite3.Row,
    body: ConfirmTerms,
    order: Approved,
    same: bool,
) -> Reply | None:
    """What still has to happen before the approved terms can count as agreed, or None."""
    before = [
        json.loads(row["reply"])
        for row in db.execute(
            "SELECT reply FROM tool_requests WHERE conversation_id = ?"
            " AND tool = 'confirm_terms' ORDER BY id",
            (conversation["id"],),
        )
    ]
    asked = [reply for reply in before if reply.get("status") == "READ_OUT"]
    if body.turns is None:
        # Without the real words, the sentence must at least have been given out and spoken.
        seconds = call_seconds(body)
        if asked and seconds is not None and seconds >= (asked[-1]["at"] or 0) + ONE_TURN_SECONDS:
            return None
    else:
        words = answer_to_read_out(body.turns, order)
        if words is not None and (not same or agrees_to_all(words, order)):
            return None
    if len(asked) >= MOST_READ_OUTS:
        return {"status": "NOT_CLEAR", "say": NOT_CLEAR}
    sentences = read_out(order)
    said = [text for who, text in body.turns or [] if who == "supplier"]
    language = language_of(said[-1]) if said else "English"
    sentence = sentences.get(language, sentences["English"])
    return {
        "status": "READ_OUT",
        "at": call_seconds(body),
        "say": f"Nothing is confirmed yet. Say exactly this, then wait for the answer: {sentence}",
        "ready": sentence,
    }


@router.post("/confirm_terms")
def confirm(body: ConfirmTerms, db: Database) -> Reply:
    def act(conversation: sqlite3.Row) -> Reply:
        try:
            answered = check_open(db, conversation)["result"]
            order = load_approved(db, conversation)
            terms = (
                rupees_to_paise(body.price_rupees),
                read_quantity(body.quantity) if order.job.buys else 1,
                read_date(body.delivery_date),
            )
            said = [words for who, words in body.turns or [] if who == "supplier"]
            if answered:
                pass  # The first answer stands.
            elif said and (names_another_price(said[-1], order) or adds_a_cost(said[-1], order)):
                terms = (None, *terms[1:])  # Even if the agent sends the approved price.
            elif first := _before_confirming(
                db,
                conversation,
                body,
                order,
                terms == (order.price_paise, order.quantity, order.day),
            ):
                return first
            result = confirm_terms(db, conversation, *terms)
        except ApprovalRefused:
            raise HTTPException(409, "There is nothing to confirm here.") from None
        if result == "MATCH":
            say = (
                "Tell them the order is confirmed, thank them and say goodbye."
                " Never say sir or madam, or ji in English."
            )
        else:
            say = "Say you must check this first and will come back. Do not agree to anything."
        return {"result": result, "say": say}

    return answer_once(db, "confirm_terms", body, act)


def run_tool(name: str, values: Reply, db: sqlite3.Connection, config: Settings) -> Reply:
    """Use a tool without the network, for text conversations. The rules are the same."""
    if name == "record_offer":
        return record(RecordOffer.model_validate(values), db)
    if name == "save_best_time":
        return save_best_time(SaveBestTime.model_validate(values), db)
    if name == "request_human":
        return request_human(RequestHuman.model_validate(values), db)
    if name == "finish_conversation":
        return finish_conversation(FinishConversation.model_validate(values), db, config)
    if name == "confirm_terms":
        return confirm(ConfirmTerms.model_validate(values), db)
    raise HTTPException(404, "There is no such tool.")
