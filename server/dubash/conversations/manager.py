"""Runs a task's conversations, up to four at once, and moves the task along."""

import asyncio
import json
import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import date, timedelta
from typing import Any, Protocol

from ..clock import india_today, now, to_text
from ..config import Settings
from ..credits import CreditGuard, NotConnected, SpendingRefused
from ..db import connect, new_id, transaction
from ..desk.approvals import approve_offer, cancel_approvals, start_confirming
from ..desk.follow_ups import due_follow_ups, keep_promise
from ..desk.offers import ask_again_about, best_offers, confirmed_offers, is_real
from ..desk.sense import Sense, judge, roughly
from ..desk.units import unit_of
from ..llm import SarvamLLM
from ..memory import find_or_add_shop, remember
from ..money import with_commas
from ..reporter.report import WRITTEN_BY_CODE, gather_facts, write_report
from ..speech import SarvamSpeech
from ..suppliers.brain import SupplierBrain
from ..suppliers.cards import RoleCard, fit_to_task, load_card, market_of
from ..suppliers.market import PriceUnknown, Usual, estimate
from ..suppliers.person import PERSON, PersonBrain, PersonLeft
from ..translate import SarvamTranslate
from ..voice_agents.real_call import CallRefused, RealCall, approve_call, check_allowed
from ..voice_agents.session import VoiceSession
from .store import Turn
from .text import TextSession

logger = logging.getLogger(__name__)

MAX_AT_ONCE = 4
# The first supplier starts alone, so that a real offer can exist for the others to hear.
# It is short, because an offer that comes later is still used in the talks that go on.
HEAD_START_SECONDS = 15.0
# How often it looks for suppliers who asked to be called again.
LOOK_SECONDS = 5.0
# On the website a practice supplier's "five minutes" are cut short. Visitors do not wait so long.
PRACTICE_BREAK = timedelta(seconds=10)
# When the user wishes for less, this many of the best shops are called a second time.
MOST_SECOND_CALLS = 2
# A shop's first call, or its call back when it was busy. Only this one uses the later card.
WAS_BUSY = (
    "(SELECT COUNT(*) FROM conversations AS talk WHERE talk.task_id = conversations.task_id"
    " AND talk.kind = 'quote' AND talk.contact_id = conversations.contact_id"
    " AND talk.improves_offer IS NULL) > 1"
)


class NotPossible(Exception):
    """The task is not in the right state for this. The text is shown to the user."""


class Session(Protocol):
    @property
    def turns(self) -> list[Turn]: ...


class ConversationManager:
    def __init__(
        self,
        settings: Settings,
        guard: CreditGuard,
        llm: SarvamLLM | None,
        speech: SarvamSpeech | None,
        *,
        translator: SarvamTranslate | None = None,
        head_start_seconds: float = HEAD_START_SECONDS,
        today: Callable[[], date] = india_today,
        real_call: Callable[[Settings, CreditGuard, str], RealCall] = RealCall,
    ) -> None:
        self._settings = settings
        self._guard = guard
        self._llm = llm
        self._speech = speech
        self._translator = translator
        self._head_start = head_start_seconds
        self._estimates: dict[str, Usual] = {}
        self._today = today
        self._real_call = real_call
        self._pool = ThreadPoolExecutor(MAX_AT_ONCE, thread_name_prefix="conversation")
        self._lock = threading.Lock()
        self._sessions: dict[str, Session] = {}
        self._people: dict[str, PersonBrain] = {}
        self._stops: dict[str, threading.Event] = {}
        self._work: dict[str, list[Future[None]]] = {}
        self.problems: dict[str, str] = {}
        self._closing = threading.Event()
        self._watcher: threading.Thread | None = None

    def recover(self) -> None:
        """After a restart, nothing resumes on its own. Confirmed offers stay valid."""
        db = connect(self._settings.database_path)
        try:
            with transaction(db):
                db.execute(
                    "UPDATE conversations SET state = 'interrupted', ended_at = ?"
                    " WHERE state = 'live'",
                    (to_text(now()),),
                )
                db.execute(
                    "UPDATE tasks SET state = 'AwaitingDealApproval' WHERE state = 'Confirming'"
                )
                for row in db.execute("SELECT id FROM tasks WHERE state = 'Talking'").fetchall():
                    self._decide_state(db, row["id"])
        finally:
            db.close()

    def watch(self) -> None:
        """Call back the suppliers who asked for it, without being told."""

        def look() -> None:
            while not self._closing.wait(LOOK_SECONDS):
                try:
                    self.follow_up()
                except Exception:
                    logger.exception("Could not look for follow-ups")

        self._watcher = threading.Thread(target=look, name="follow-ups", daemon=True)
        self._watcher.start()

    def close(self) -> None:
        self._closing.set()
        if self._watcher:
            self._watcher.join()
        for stop in self._stops.values():
            stop.set()
        self._pool.shutdown(wait=True, cancel_futures=True)

    @property
    def busy(self) -> bool:
        return any(not work.done() for works in self._work.values() for work in works)

    @property
    def busy_alone(self) -> bool:
        """Working without a person. A game mostly waits for someone to type."""
        return self.busy and not self._people

    def answer(self, conversation_id: str, words: str) -> None:
        """The person who plays the supplier has typed something."""
        person = self._people.get(conversation_id)
        if person is None or not person.answer(words):
            raise NotPossible("Dubash is not waiting for an answer now.")

    def waits_for_person(self, conversation_id: str) -> bool:
        person = self._people.get(conversation_id)
        return person is not None and person.waiting.is_set()

    def turns_now(self, conversation_id: str) -> list[Turn] | None:
        """What was said so far in a running conversation."""
        session = self._sessions.get(conversation_id)
        return session.turns if session else None

    def wait(self, task_id: str, timeout: float = 30) -> None:
        for future in list(self._work.get(task_id, [])):
            future.result(timeout)

    # The first approval

    def start_quotes(self, task_id: str, session_type: str) -> None:
        self._check_ready(session_type)
        usual = self._find_usual_price(task_id)
        db = connect(self._settings.database_path)
        try:
            limit, quantity = db.execute(
                "SELECT max_price_paise, quantity FROM tasks WHERE id = ?", (task_id,)
            ).fetchone()
            known = self._estimates.get(task_id)
            cheapest, sure = (known.cheapest, known.sure) if known else (None, True)
            if judge(limit, usual, quantity, cheapest, sure) is Sense.HOPELESS:
                raise NotPossible(
                    f"I called nobody. This usually costs about ₹{with_commas(roughly(usual))}, so"
                    " nobody will do it for your highest price. Name a higher one."
                )
            with transaction(db):
                self._move(db, task_id, ("AwaitingPlanApproval",), "Talking")
                moment = to_text(now())
                conversations = []
                for row in db.execute(
                    "SELECT contact_id, card_id FROM task_contacts WHERE task_id = ?"
                    " ORDER BY position",
                    (task_id,),
                ).fetchall():
                    conversation = new_id("conv")
                    db.execute(
                        "INSERT INTO conversations"
                        " (id, task_id, contact_id, kind, session_type, state, started_at)"
                        " VALUES (?, ?, ?, 'quote', ?, 'live', ?)",
                        (conversation, task_id, row["contact_id"], session_type, moment),
                    )
                    conversations.append((conversation, row["card_id"]))
                if not conversations:
                    raise NotPossible("This task is for real shops. Approve each call by itself.")
        finally:
            db.close()
        stop = self._stops[task_id] = threading.Event()
        first_done = threading.Event()
        left = [len(conversations)]

        def run(index: int, conversation: str, card_id: str) -> None:
            try:
                if index:
                    self._wait_for_offer(task_id, first_done, stop)
                if not stop.is_set():
                    began = time.monotonic()
                    self._talk(conversation, card_id, session_type, stop)
                    if self._settings.public_demo:
                        self._ask_again_soon(task_id, conversation, card_id, session_type, stop)
                    logger.info("%s took %.0f s", card_id, time.monotonic() - began)
                else:
                    self._interrupted(conversation)
            finally:
                if not index:
                    first_done.set()
                with self._lock:
                    left[0] -= 1
                    last = left[0] == 0
                if last:
                    self._finish_quotes(task_id)

        self._work[task_id] = [
            self._pool.submit(run, index, conversation, card_id)
            for index, (conversation, card_id) in enumerate(conversations)
        ]

    def _ask_again_soon(
        self,
        task_id: str,
        conversation: str,
        card_id: str,
        session_type: str,
        stop: threading.Event,
    ) -> None:
        """On the website, a busy practice supplier is called back while the others still talk."""
        db = connect(self._settings.database_path)
        try:
            promised = db.execute(
                "SELECT follow_ups.id, follow_ups.contact_id FROM follow_ups JOIN conversations"
                " ON conversations.task_id = follow_ups.task_id"
                " AND conversations.contact_id = follow_ups.contact_id"
                " WHERE conversations.id = ? AND follow_ups.state = 'waiting' AND due_at <= ?",
                (conversation, to_text(now() + PRACTICE_BREAK)),
            ).fetchone()
            if not promised or stop.wait(PRACTICE_BREAK.total_seconds()):
                return
            again = new_id("conv")
            with transaction(db):
                db.execute(
                    "UPDATE follow_ups SET state = 'started' WHERE id = ?", (promised["id"],)
                )
                db.execute(
                    "INSERT INTO conversations"
                    " (id, task_id, contact_id, kind, session_type, state, started_at)"
                    " VALUES (?, ?, ?, 'quote', ?, 'live', ?)",
                    (again, task_id, promised["contact_id"], session_type, to_text(now())),
                )
        finally:
            db.close()
        self._talk(again, card_id, session_type, stop, again=True)

    def _wait_for_offer(
        self, task_id: str, first_done: threading.Event, stop: threading.Event
    ) -> None:
        waited = 0.0
        while waited < self._head_start and not (first_done.is_set() or stop.is_set()):
            db = connect(self._settings.database_path)
            try:
                if db.execute(
                    "SELECT 1 FROM offers JOIN conversations"
                    " ON conversations.id = offers.conversation_id"
                    " WHERE task_id = ? AND confirmed = 1 AND valid = 1",
                    (task_id,),
                ).fetchone():
                    return
            finally:
                db.close()
            first_done.wait(0.5)
            waited += 0.5

    def _finish_quotes(self, task_id: str) -> None:
        db = connect(self._settings.database_path)
        try:
            task = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if task["state"] != "Talking":
                return
            language, text = self._report(gather_facts(db, task_id), task["user_language"])
            with transaction(db):
                # The user may have cancelled while the report was translated.
                state = db.execute("SELECT state FROM tasks WHERE id = ?", (task_id,)).fetchone()
                if state["state"] != "Talking":
                    return
                self._decide_state(db, task_id)
                db.execute(
                    "INSERT OR REPLACE INTO reports VALUES (?, ?, ?, ?)",
                    (task_id, language, text, to_text(now())),
                )
        finally:
            db.close()

    def _report(self, facts: dict[str, Any], language: str) -> tuple[str, str]:
        """Code writes Hindi and English. Other languages are translated, or stay English."""
        if language in WRITTEN_BY_CODE:
            return language, write_report(facts, language)
        english = write_report(facts, "English")
        if self._translator:
            try:
                names = [supplier["name"] for supplier in facts["suppliers"]]
                return language, self._translator.from_english(english, language, names)
            except Exception as problem:
                # Anything that goes wrong here must not cost the user the report itself.
                logger.warning("The report stays in English: %s", type(problem).__name__)
        return "English", english

    @staticmethod
    def _decide_state(db: sqlite3.Connection, task_id: str) -> None:
        state = "AwaitingDealApproval" if best_offers(db, task_id) else "NoGoodOffer"
        db.execute("UPDATE tasks SET state = ? WHERE id = ?", (state, task_id))

    # Calling again

    def follow_up(self) -> None:
        """Start every follow-up that is due. The user's first approval covers these suppliers."""
        if self._llm is None or self._speech is None:
            return
        db = connect(self._settings.database_path)
        try:
            due = due_follow_ups(db, now())
            for row in due:
                self._call_again(db, row)
        finally:
            db.close()

    def _call_again(self, db: sqlite3.Connection, row: sqlite3.Row) -> None:
        task_id, conversation = row["task_id"], new_id("conv")
        try:
            self._check_ready(row["session_type"])
        except NotPossible as problem:
            logger.warning("A follow-up was not made: %s", problem)
            db.execute("UPDATE follow_ups SET state = 'missed' WHERE id = ?", (row["id"],))
            return
        try:
            with transaction(db):
                self._move(db, task_id, ("AwaitingDealApproval", "NoGoodOffer"), "Talking")
                db.execute("UPDATE follow_ups SET state = 'started' WHERE id = ?", (row["id"],))
                db.execute(
                    "INSERT INTO conversations"
                    " (id, task_id, contact_id, kind, session_type, state, started_at)"
                    " VALUES (?, ?, ?, 'quote', ?, 'live', ?)",
                    (conversation, task_id, row["contact_id"], row["session_type"], to_text(now())),
                )
        except NotPossible:
            return  # Another supplier of this task is being called. It comes after that.
        stop = self._stops[task_id] = threading.Event()

        def run() -> None:
            try:
                self._talk(conversation, row["card_id"], row["session_type"], stop, again=True)
            finally:
                self._finish_quotes(task_id)

        self._work[task_id] = [self._pool.submit(run)]

    def bargain_again(self, task_id: str) -> list[str]:
        """The user wishes for less. The best shops are asked once more, and every offer stays.

        Returns their names, or nothing if they were all asked twice already."""
        db = connect(self._settings.database_path)
        try:
            with transaction(db):
                offers = best_offers(db, task_id) or sorted(
                    (one for one in confirmed_offers(db, task_id) if not one["problems"]),
                    key=lambda one: one["all_in_paise"],
                )
                calls = []
                for offer in offers:
                    before = db.execute(
                        "SELECT conversations.session_type, card_id, contacts.name,"  # noqa: S608
                        f" {WAS_BUSY} AS was_busy FROM conversations"
                        " JOIN contacts ON contacts.id = conversations.contact_id"
                        " JOIN task_contacts ON task_contacts.task_id = conversations.task_id"
                        " AND task_contacts.contact_id = conversations.contact_id"
                        " WHERE conversations.id = ?",
                        (offer["conversation_id"],),
                    ).fetchone()
                    asked = db.execute(
                        "SELECT 1 FROM conversations WHERE task_id = ? AND contact_id = ?"
                        " AND improves_offer IS NOT NULL",
                        (task_id, offer["contact_id"]),
                    ).fetchone()
                    if before is None or asked or before["card_id"] == PERSON:
                        continue
                    calls.append((offer, before))
                    if len(calls) == MOST_SECOND_CALLS:
                        break
                if not calls:
                    return []
                self._check_ready(calls[0][1]["session_type"])
                self._move(db, task_id, ("AwaitingDealApproval", "NoGoodOffer"), "Talking")
                started = []
                for offer, before in calls:
                    conversation = new_id("conv")
                    db.execute(
                        "INSERT INTO conversations (id, task_id, contact_id, kind, session_type,"
                        " state, started_at, improves_offer)"
                        " VALUES (?, ?, ?, 'quote', ?, 'live', ?, ?)",
                        (
                            conversation,
                            task_id,
                            offer["contact_id"],
                            before["session_type"],
                            to_text(now()),
                            offer["id"],
                        ),
                    )
                    ask_again_about(db, offer["id"], conversation)
                    started.append((conversation, offer, before))
        finally:
            db.close()
        stop = self._stops[task_id] = threading.Event()
        left = [len(started)]

        def run(conversation: str, offer: dict[str, Any], before: sqlite3.Row) -> None:
            try:
                self._talk(
                    conversation,
                    before["card_id"],
                    before["session_type"],
                    stop,
                    offered=(offer["price_paise"], date.fromisoformat(offer["delivery_date"])),
                    again=bool(before["was_busy"]),
                )
            finally:
                with self._lock:
                    left[0] -= 1
                    last = left[0] == 0
                if last:
                    self._finish_quotes(task_id)

        self._work[task_id] = [self._pool.submit(run, *one) for one in started]
        return [before["name"] for _, _, before in started]

    # Real shops

    def call_shop(self, shop_id: str, last_four: str) -> str:
        """Phone one real person, once. The four digits are the user's approval of this call."""
        self._check_ready("voice")
        db = connect(self._settings.database_path)
        try:
            shop = db.execute("SELECT * FROM shops WHERE id = ?", (shop_id,)).fetchone()
            if shop is None:
                raise NotPossible("This shop is not in the list.")
            if last_four != shop["phone"][-4:]:
                raise NotPossible("These are not the last four digits. Nobody was called.")
            task_id = shop["task_id"]
            if not is_real(db, task_id):
                raise NotPossible(
                    "This task has practice suppliers, and their prices are not real."
                    " Make a task for real shops only."
                )
            check_allowed(self._settings, now())
            conversation = new_id("conv")
            with transaction(db):
                self._move(
                    db,
                    task_id,
                    ("AwaitingPlanApproval", "AwaitingDealApproval", "NoGoodOffer"),
                    "Talking",
                )
                contact = find_or_add_shop(db, shop["name"], shop["phone"])
                db.execute(
                    "INSERT INTO conversations"
                    " (id, task_id, contact_id, kind, session_type, state, started_at)"
                    " VALUES (?, ?, ?, 'quote', 'voice', 'live', ?)",
                    (conversation, task_id, contact, to_text(now())),
                )
                approve_call(db, conversation, shop["phone"])
        except CallRefused as refused:
            raise NotPossible(str(refused)) from None
        finally:
            db.close()

        def run() -> None:
            try:
                result = self._real_call(self._settings, self._guard, conversation).run()
                if result.status != "connected":
                    self.problems[conversation] = f"The call was not held: {result.status}."
                elif not result.has_words:
                    self.problems[conversation] = "The words of this call are not available."
            except (CallRefused, NotConnected, SpendingRefused, ConnectionError) as problem:
                self.problems[conversation] = str(problem)
            except Exception:
                logger.exception("The call %s failed", conversation)
                self.problems[conversation] = "This call stopped because of an error."
            finally:
                self._interrupted(conversation)
                self._finish_quotes(task_id)

        self._work[task_id] = [self._pool.submit(run)]
        return conversation

    # The second approval

    def confirm_offer(self, offer_id: str) -> str:
        """Uses the approval at once. Confirming runs in text until its voice agent exists."""
        self._check_ready("text")
        db = connect(self._settings.database_path)
        try:
            with transaction(db):
                row = db.execute(
                    "SELECT conversations.task_id, offers.price_paise,"  # noqa: S608 (fixed words)
                    " offers.delivery_date,"
                    " task_contacts.card_id"
                    f", {WAS_BUSY} AS called_before"
                    " FROM offers JOIN conversations ON conversations.id = offers.conversation_id"
                    " JOIN task_contacts ON task_contacts.task_id = conversations.task_id"
                    " AND task_contacts.contact_id = conversations.contact_id"
                    " WHERE offers.id = ?",
                    (offer_id,),
                ).fetchone()
                if row is None:
                    raise NotPossible("This offer does not exist.")
                if row["card_id"] == PERSON:
                    raise NotPossible("This was a practice game, so there is nothing to approve.")
                approval = approve_offer(db, row["task_id"], offer_id)
                conversation = start_confirming(db, approval, "text")
        finally:
            db.close()
        task_id = row["task_id"]
        stop = self._stops[task_id] = threading.Event()

        def run() -> None:
            try:
                self._talk(
                    conversation,
                    row["card_id"],
                    "text",
                    stop,
                    (row["price_paise"], date.fromisoformat(row["delivery_date"])),
                    again=bool(row["called_before"]),
                )
            finally:
                self._leave_confirming(task_id)

        self._work[task_id] = [self._pool.submit(run)]
        return conversation

    def _leave_confirming(self, task_id: str) -> None:
        """If nobody answered, the choice goes back to the user."""
        db = connect(self._settings.database_path)
        try:
            db.execute(
                "UPDATE tasks SET state = 'AwaitingDealApproval'"
                " WHERE id = ? AND state = 'Confirming'",
                (task_id,),
            )
            row = db.execute(
                "SELECT id, outcome FROM conversations WHERE task_id = ? AND kind = 'confirm'"
                " ORDER BY rowid DESC LIMIT 1",
                (task_id,),
            ).fetchone()
            if row and row["outcome"] == "busy":
                self.problems[row["id"]] = (
                    "The supplier had no time, so nothing is confirmed. Approve again to retry."
                )
        finally:
            db.close()

    def cancel(self, task_id: str) -> None:
        db = connect(self._settings.database_path)
        try:
            with transaction(db):
                self._move(
                    db,
                    task_id,
                    (
                        "AwaitingPlanApproval",
                        "Talking",
                        "AwaitingDealApproval",
                        "Confirming",
                        "NoGoodOffer",
                    ),
                    "Cancelled",
                )
                cancel_approvals(db, task_id)
        finally:
            db.close()
        if task_id in self._stops:
            self._stops[task_id].set()

    # One conversation

    def _talk(
        self,
        conversation: str,
        card_id: str,
        session_type: str,
        stop: threading.Event,
        agreed: tuple[int, date] | None = None,
        again: bool = False,
        offered: tuple[int, date] | None = None,
    ) -> None:
        try:
            if card_id == PERSON:
                brain = self._people[conversation] = PersonBrain(stop)
                card = brain.card
            else:
                card = self._fitted(load_card(card_id, again), conversation)
                brain = SupplierBrain(card, self._llm, self._today(), conversation)
            if agreed:
                brain.already_offered(*agreed)
            elif offered:
                brain.called_again(*offered)
            if session_type == "voice":
                voice = VoiceSession(
                    self._settings,
                    self._guard,
                    self._speech,
                    brain,
                    card.voice.speaker,
                    conversation,
                    stop=stop,
                )
                self._sessions[conversation] = voice
                asyncio.run(voice.run())
            else:
                text = TextSession(
                    self._settings,
                    self._llm,
                    brain,
                    conversation,
                    confirming=agreed is not None,
                    stop=stop,
                )
                self._sessions[conversation] = text
                text.run()
            db = connect(self._settings.database_path)
            try:
                remember(db, conversation)
                with transaction(db):
                    keep_promise(db, conversation)
                    if self._settings.public_demo:
                        db.execute(
                            "UPDATE follow_ups SET due_at = MIN(due_at, ?) WHERE state = 'waiting'"
                            " AND (task_id, contact_id) IN"
                            " (SELECT task_id, contact_id FROM conversations WHERE id = ?)",
                            (to_text(now() + PRACTICE_BREAK), conversation),
                        )
            finally:
                db.close()
        except (SpendingRefused, PersonLeft) as refused:
            self.problems[conversation] = str(refused)
            self._interrupted(conversation)
        except Exception:
            logger.exception("Conversation %s failed", conversation)
            self.problems[conversation] = "This conversation stopped because of an error."
            self._interrupted(conversation)
        finally:
            self._sessions.pop(conversation, None)
            self._people.pop(conversation, None)

    def _find_usual_price(self, task_id: str) -> int:
        db = connect(self._settings.database_path)
        try:
            task = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if task is None:
                raise NotPossible("There is no such task.")
            if task["usual_price_paise"]:
                return task["usual_price_paise"]
            try:
                known = estimate(
                    self._llm,
                    task["job"],
                    task["item"],
                    task["quantity"],
                    json.loads(task["shareable_facts"]),
                    self._today(),
                )
            except SpendingRefused as refused:
                raise NotPossible(str(refused)) from None
            except Exception as problem:
                if not isinstance(problem, PriceUnknown):
                    logger.exception("The usual price could not be found")
                raise NotPossible(
                    "I could not work out what this usually costs. Please describe it more exactly."
                ) from None
            self._estimates[task_id], usual = known, known.paise
            db.execute("UPDATE tasks SET usual_price_paise = ? WHERE id = ?", (usual, task_id))
            return usual
        finally:
            db.close()

    def _fitted(self, card: RoleCard, conversation: str) -> RoleCard:
        db = connect(self._settings.database_path)
        try:
            task = db.execute(
                "SELECT tasks.id, item, quantity, needed_by FROM tasks"
                " JOIN conversations ON conversations.task_id = tasks.id"
                " WHERE conversations.id = ?",
                (conversation,),
            ).fetchone()
        finally:
            db.close()
        days_left = (date.fromisoformat(task["needed_by"]) - self._today()).days
        unit = unit_of(task["item"])
        return fit_to_task(
            card.model_copy(update={"sold_by": unit.one if unit else ""}),
            self._find_usual_price(task["id"]),
            task["quantity"],
            days_left,
            market_of(task["item"], self._today()),
        )

    def _interrupted(self, conversation: str) -> None:
        db = connect(self._settings.database_path)
        try:
            db.execute(
                "UPDATE conversations SET state = 'interrupted', ended_at = ?"
                " WHERE id = ? AND state = 'live'",
                (to_text(now()), conversation),
            )
        finally:
            db.close()

    def _check_ready(self, session_type: str) -> None:
        if self._llm is None or self._speech is None:
            raise NotPossible("Set SARVAM_API_KEY in .env, then restart the server.")
        if session_type == "voice" and not self._settings.live_voice_enabled:
            raise NotPossible("Live voice is off. Set LIVE_VOICE_ENABLED=true to allow it.")

    @staticmethod
    def _move(db: sqlite3.Connection, task_id: str, allowed: tuple[str, ...], to: str) -> None:
        row = db.execute("SELECT state FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None or row["state"] not in allowed:
            raise NotPossible("This step is not possible for the task right now.")
        db.execute("UPDATE tasks SET state = ? WHERE id = ?", (to, task_id))
