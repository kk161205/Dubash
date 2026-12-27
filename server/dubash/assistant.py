"""Dubash as one voice in the computer: a request goes in, and a decision comes out.

It asks only for what it cannot know, then plans, searches, talks, bargains and calls back by
itself. It speaks again when there is a result. Saying yes to that result is the only approval,
and it counts for exactly the offer that was spoken.
"""

import logging
import re
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from .clock import india_today, now
from .config import Settings
from .conversations.manager import ConversationManager, NotPossible
from .credits import SpendingRefused
from .db import connect, transaction
from .desk.approvals import ApprovalRefused
from .desk.brief import NOBODY
from .desk.follow_ups import next_call
from .desk.offers import NOT_SURE, SAID_NO, SAID_YES, best_offers
from .finder.suppliers import find_suppliers
from .finder.web import SearchFailed
from .languages import LANGUAGES
from .money import with_commas
from .planner.plan import PlanFailed, TaskCard, make_plan
from .requests import NewTask, Shop, Supplier, TaskRefused, add_shops, add_task

logger = logging.getLogger(__name__)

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

YES = re.compile(
    r"\bgo (?:ahead|for it)\b|\bdo it\b|\bbook it\b|\bplease do\b|कर दो|कर दीजिए|कर दें|"
    r"बढ़ो|बढ़िए|मंज़ूर|मंजूर"
    r"|হ্যাঁ|হ্যা|ঠিক আছে|હા|બરાબર|ಹೌದು|ಸರಿ|അതെ|ശരി|(?<![\u0900-\u097f])(?:हो|होय|चालेल)(?![\u0900-\u097f])"
    r"|ହଁ|ଠିକ୍|ਹਾਂ|ਠੀਕ|ஆம்|ஆமா|சரி|అవును|సరే",
    re.IGNORECASE,
)
NO = re.compile(
    # Only a first "ना" is a no. "कर दो ना" is a friendly yes.
    r"\bcancel\b|\bstop\b|\bdon.?t\b|\bnever\b|रुको|मत |रद्द|रहने द"
    r"|^\W*(?:जी\W+|ji\W+)?(?:ना|na|naa)(?![\w\u0900-\u0963])"
    r"|নয়|(?<!\S)না(?![^\s.,!?।])|નહીં|(?<!\S)ના(?![^\s.,!?।])"
    r"|ಇಲ್ಲ|ಬೇಡ|ഇല്ല|വേണ്ട|नको|नाही|ନାହିଁ|(?<!\S)ନା(?![^\s.,!?।])|ਨਹੀਂ|(?<!\S)ਨਾ(?![^\s.,!?।])|இல்லை|வேண்டாம்|లేదు|వద్దు",
    re.IGNORECASE,
)
STOP = re.compile(
    r"\b(?:stop|cancel|forget it|leave it)\b|रुको|रुक जाओ|रद्द|बंद कर|रहने द|থামো|বাতিল|રોકો|રદ|ನಿಲ್ಲಿಸು|ರದ್ದು"
    r"|നിർത്തൂ|റദ്ദാക്കൂ|थांब|ବନ୍ଦ|ਰੁਕੋ|ਰੱਦ|நிறுத்து|ரத்து|ఆపు|రద్దు",
    re.IGNORECASE,
)
MY_NAME = re.compile(
    r"\b(?:my name is|call me)\s+([A-Za-z][\w'-]{1,30})|मेरा नाम\s+(\S{2,30})", re.IGNORECASE
)

QUESTIONS = {
    "item": ("what you need", "आपको क्या चाहिए"),
    "quantity": ("how many you need", "कितने चाहिए"),
    "price": ("the most you will pay for one", "एक के ज़्यादा से ज़्यादा कितने रुपये देंगे"),
    "job price": (
        "the most you will pay for the whole job",
        "पूरे काम के ज़्यादा से ज़्यादा कितने रुपये देंगे",
    ),
    "place": ("which area and town you are in", "आप किस इलाक़े और शहर में हैं"),
}


def says_yes(words: str) -> bool | None:
    """True or False for a clear answer, and None for anything else."""
    if NO.search(words) or SAID_NO.search(words):
        return False
    if NOT_SURE.search(words) or "?" in words:
        return None
    return True if YES.search(words) or SAID_YES.search(words) else None


@dataclass
class Line:
    """Something that Dubash says aloud."""

    number: int = 0
    text: str = ""
    language: str = "Hindi"


@dataclass
class Assistant:
    manager: ConversationManager
    database: Any
    llm: Any
    search: Any = None
    speech: Any = None
    translator: Any = None
    voice: bool = False
    # Counts this step towards a website visitor's daily share, and refuses if it is used up.
    count: Callable[[str], None] = lambda what: None
    state: str = "idle"
    line: Line = field(default_factory=Line)
    task: str | None = None
    _said: list[str] = field(default_factory=list)
    _asked: int = 0
    _offer: str | None = None
    _report_at: str | None = None
    _said_waiting: bool = False
    _searching: threading.Thread | None = None
    _shops: int | None = None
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
            if self.state == "deciding":
                self._decide(words)
            elif self.state in ("working", "confirming"):
                self._while_working(words)
            else:
                self._request(words)

    def _decide(self, words: str) -> None:
        answer = says_yes(words)
        if answer is None:
            self._say(
                "I did not catch a clear yes or no. Shall I go ahead?",
                "मुझे साफ़ हाँ या ना नहीं सुनाई दिया। क्या मैं आगे बढ़ूँ?",
            )
        elif answer:
            try:
                self.count("deal")
                self.manager.confirm_offer(self._offer)
            except (NotPossible, ApprovalRefused) as problem:
                self._say(str(problem), str(problem))
                return
            self.state = "confirming"
            self._say("All right, I am confirming it now.", "ठीक है, मैं अभी पक्का करता हूँ।")
        else:
            self._cancel()
            self._say("All right. Nothing was ordered.", "ठीक है। कुछ भी ऑर्डर नहीं हुआ है।")

    def _while_working(self, words: str) -> None:
        if STOP.search(words):
            self._cancel()
            self._say("I have stopped. Nothing was ordered.", "मैंने रोक दिया। कुछ भी ऑर्डर नहीं हुआ है।")
        elif self.state == "working" and self._result():
            # There is an offer already, and only a call back is still to come.
            self._tell_result()
        else:
            self._say(
                "I am still working on it. I will tell you when I have a result.",
                "मैं अभी काम कर रहा हूँ। नतीजा मिलते ही बताऊँगा।",
            )

    def _cancel(self) -> None:
        if self.task:
            try:
                self.manager.cancel(self.task)
            except NotPossible:
                logger.info("The task had already ended")
        self._forget_request()

    def _forget_request(self) -> None:
        self.state, self.task, self._offer = "idle", None, None
        self._said, self._asked, self._shops = [], 0, None

    # A new request

    def _request(self, words: str) -> None:
        if self.state == "done":
            self._forget_request()
        if self._said and STOP.search(words):
            self._forget_request()
            self._say("All right, I will leave it.", "ठीक है, रहने देते हैं।")
            return
        self.count("plan")
        self._said.append(f"User: {words}")
        try:
            card = make_plan(self.llm, "\n".join(self._said), india_today())
        except (PlanFailed, SpendingRefused) as problem:
            self._said.pop()
            self._say(str(problem), "मैं समझ नहीं पाया। कृपया फिर से कहिए।")
            return
        if len(self._said) == 1:
            self.remember(language=card.user_language)
        about = self.about()
        if card.place:
            self.remember(place=card.place)
        else:
            card.place = about.get("place")
        missing = self._missing(card)
        if missing:
            self._ask(missing)
        else:
            self._start(card, about.get("name"))

    def _missing(self, card: TaskCard) -> list[str]:
        missing = []
        if not card.item:
            return ["item"]
        if card.quantity is None and card.job == "buy":
            if self._asked < 2:
                missing.append("quantity")
            else:
                card.quantity = 1
        if card.max_price_rupees is None:
            missing.append("job price" if card.job == "repair" else "price")
        if not card.place and self.search and not self._asked:
            missing.append("place")
        return missing

    def _ask(self, missing: list[str]) -> None:
        self._asked += 1
        self.state = "asking"
        english = " and ".join(QUESTIONS[name][0] for name in missing)
        hindi = ", और ".join(QUESTIONS[name][1] for name in missing)
        self._say(f"Tell me {english}.", f"बताइए, {hindi}?")
        self._said.append(f"Dubash asked: {english}")

    def _start(self, card: TaskCard, name: str | None) -> None:
        needed_by = card.needed_by or india_today() + timedelta(days=USUAL_DAYS)
        task = NewTask(
            # Every practice talk starts in Hindi.
            user_name=name or NOBODY,
            user_language=self.about().get("language", card.user_language),
            job=card.job,
            item=card.item,
            quantity=card.quantity or 1,
            needed_by=needed_by,
            max_price_rupees=card.max_price_rupees.replace(",", ""),
            shareable_facts=card.shareable_facts,
            suppliers=[Supplier(name=one, language="Hindi") for one in PRACTICE[card.job]],
        )
        try:
            self.count("talk")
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
        self._said.append("Dubash started to look for offers.")
        if card.place and self.search:
            self._searching = threading.Thread(
                target=self._find, args=(self.task, card), name="search", daemon=True
            )
            self._searching.start()
        self._say(
            "I am on it. I will tell you when I have a result.",
            "ठीक है, मैं काम पर लग गया हूँ। नतीजा मिलते ही बताऊँगा।",
        )

    def _find(self, task: str, card: TaskCard) -> None:
        """Real shops, for the user to see. A failure must not stop the bargaining."""
        shops: list[Shop] = []
        try:
            self.count("find")
            found = find_suppliers(
                self.search, self.llm, card.item, card.place, repair=card.job == "repair"
            )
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
            self._shops = len(shops)

    # What happens by itself

    def look(self) -> None:
        """Notice what has changed. The window asks for this every second."""
        with self._lock:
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
                self._say(
                    "It is done. The deal is confirmed." + self._practice[0],
                    "हो गया। सौदा पक्का है।" + self._practice[1],
                )
                self.state = "done"
            elif state == "Talking":
                if self.state == "deciding":
                    self.state = "working"
                    self._say(
                        "A supplier who was busy has time now. One moment, I am asking the price.",
                        "जो सप्लायर व्यस्त थे, उनके पास अब समय है। एक पल, मैं उनसे दाम पूछ रहा हूँ।",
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
        return bool(self._searching and self._searching.is_alive())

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
            " बस एक पल में फिर पूछता हूँ। उसके बाद नतीजा बताऊँगा।",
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

    def _called_back(self) -> bool:
        db = connect(self.database)
        try:
            return bool(
                db.execute(
                    "SELECT 1 FROM conversations WHERE task_id = ? AND kind = 'quote'"
                    " GROUP BY contact_id HAVING COUNT(*) > 1",
                    (self.task,),
                ).fetchone()
            )
        finally:
            db.close()

    def _tell_result(self) -> None:
        text, language, offer, written = self._result()
        if self._called_back():
            intro = {
                "English": "I have called back the AI supplier who was busy. ",
                "Hindi": "जो AI सप्लायर व्यस्त थे, उनसे मैंने फिर बात की। ",
            }
        else:
            intro = {
                "English": "I spoke to four AI suppliers. ",
                "Hindi": "मैंने चार AI सप्लायरों से बात की। ",
            }
        self._report_at, self._offer = written, offer
        self._speak(intro.get(language, "") + text, language)
        if offer:
            self.state = "deciding"
        else:
            # The next words, such as "then 750", continue this request.
            self._said.append("Dubash found no offer within that price.")
            self.state = "asking"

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
        language = self.about().get("language", "Hindi")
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

    def _speak(self, text: str, language: str) -> None:
        self.line = Line(self.line.number + 1, text, language)

    # What Dubash remembers

    def about(self) -> dict[str, str]:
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
                "state": self.state,
                "say": {
                    "number": self.line.number,
                    "text": self.line.text,
                    "language": LANGUAGES[self.line.language].code,
                },
                "task": self.task,
                "steps": self._steps() if self.task else [],
                "about": self.about(),
            }

    def _steps(self) -> list[dict[str, str]]:
        db = connect(self.database)
        try:
            rows = db.execute(
                "SELECT contacts.name, conversations.state, conversations.outcome,"
                " (SELECT price_paise FROM offers WHERE conversation_id = conversations.id"
                " AND valid = 1) AS price FROM conversations"
                " JOIN contacts ON contacts.id = conversations.contact_id"
                " WHERE task_id = ? AND kind = 'quote' AND NOT EXISTS (SELECT 1 FROM conversations"
                " AS newer WHERE newer.task_id = conversations.task_id AND newer.kind = 'quote'"
                " AND newer.contact_id = conversations.contact_id"
                " AND newer.rowid > conversations.rowid) ORDER BY conversations.rowid",
                (self.task,),
            ).fetchall()
        finally:
            db.close()
        steps = [
            {
                "who": row["name"],
                "state": "live" if row["state"] == "live" else (row["outcome"] or "ended"),
                "price_paise": row["price"],
            }
            for row in rows
        ]
        if self._still_searching:
            steps.insert(0, {"who": "shops", "state": "live", "price_paise": None})
        elif self._shops is not None:
            steps.insert(0, {"who": "shops", "state": str(self._shops), "price_paise": None})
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
    )
