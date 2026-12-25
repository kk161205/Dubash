"""A real person plays the supplier by typing. It is the most honest test of Dubash."""

import queue
import threading

from pydantic import BaseModel

from ..conversations.store import language_of
from .brain import MAX_TURNS, SupplierReply
from .cards import Languages, RoleCard, Voice

# What `task_contacts` holds instead of a role card.
PERSON = "you"
WAIT_SECONDS = 120.0


class Round(BaseModel):
    """What the player sells, and what the buyer would pay. The limit is shown at the end."""

    item: str
    quantity: int
    cost_paise: int
    limit_paise: int


ROUNDS = [
    Round(item="plastic chairs", quantity=50, cost_paise=60000, limit_paise=70000),
    Round(item="cotton bedsheets", quantity=20, cost_paise=36000, limit_paise=45000),
    Round(item="steel water bottles", quantity=100, cost_paise=17000, limit_paise=22000),
]


class PersonLeft(Exception):
    """Nobody typed an answer for a long time, or the task was cancelled."""


class PersonBrain:
    """Has the same `reply_to` as a practice supplier, but waits for a person to answer."""

    def __init__(self, stop: threading.Event, wait_seconds: float = WAIT_SECONDS) -> None:
        self.card = RoleCard(
            id=PERSON,
            display_name="You",
            persona="A real person.",
            languages=Languages(start="Hindi"),
            voice=Voice(model="bulbul:v4-flash", speaker="none"),
        )
        self._stop = stop
        self._wait_seconds = wait_seconds
        self._typed: queue.Queue[str] = queue.Queue(maxsize=1)
        self.waiting = threading.Event()
        self._turns = 0

    def answer(self, words: str) -> bool:
        """False if it is not the person's turn."""
        if not self.waiting.is_set():
            return False
        self.waiting.clear()
        self._typed.put_nowait(words)
        return True

    def reply_to(self, heard: str) -> SupplierReply:
        self.waiting.set()
        waited = 0.0
        while waited < self._wait_seconds and not self._stop.is_set():
            try:
                words = self._typed.get(timeout=0.2)
            except queue.Empty:
                waited += 0.2
                continue
            self._turns += 1
            return SupplierReply(words, language_of(words), None, self._turns >= MAX_TURNS)
        self.waiting.clear()
        raise PersonLeft("You did not answer for a while, so Dubash hung up.")
