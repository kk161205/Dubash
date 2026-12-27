"""The public website. Strangers try Dubash with practice suppliers and our own key.

Each visitor gets a separate database, so nobody can see another person's task. All of
them share one spending limit, which `CreditGuard` checks before every paid request.
"""

import logging
import shutil
import threading
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from fastapi import HTTPException

from .assistant import Assistant, make_assistant
from .clock import india_today
from .config import Settings
from .conversations.manager import ConversationManager
from .credits import CreditGuard
from .db import create_tables
from .llm import SarvamLLM
from .requests import Busy
from .speech import SarvamSpeech
from .translate import SarvamTranslate

logger = logging.getLogger(__name__)

# What one visitor may do in a day.
A_DAY = {
    "plan": 15,
    "chat": 80,
    "speech": 40,
    "talk": 8,
    "deal": 6,
    "report": 6,
    "game": 5,
    "document": 3,
    "find": 5,
    "voice": 50,
}
# What all visitors together may do in a day. The free search has a monthly limit.
FOR_ALL = {"find": 30}
EVERYONE = "everyone"
# People who share an internet connection count together, but get more room.
SAME_ADDRESS = 4
MAX_VISITORS = 120
# Each job holds four talks. Sarvam limits requests by the minute, and more would slow all down.
MAX_TASKS_AT_ONCE = 3
FORGET_AFTER_SECONDS = 2 * 60 * 60
# When every place is taken, somebody who left a while ago makes room.
MAKE_ROOM_AFTER_SECONDS = 2 * 60
# Somebody who only opened the page, such as a link preview, makes room first.
ONLY_LOOKED_SECONDS = 20


@dataclass
class Visitor:
    settings: Settings
    manager: ConversationManager
    assistant: Assistant
    seen: float = field(default_factory=time.monotonic)
    asked: bool = False


class Visitors:
    def __init__(
        self,
        settings: Settings,
        guard: CreditGuard,
        llm: SarvamLLM | None,
        speech: SarvamSpeech | None,
        translator: SarvamTranslate | None = None,
        clock: Callable[[], float] = time.monotonic,
        search: Any = None,
    ) -> None:
        self._settings = settings
        self._guard = guard
        self._llm = llm
        self._speech = speech
        self._translator = translator
        self._clock = clock
        self._search = search
        self._lock = threading.Lock()
        self._visitors: dict[str, Visitor] = {}
        self._used: Counter[tuple[str, str, str]] = Counter()

    def get(self, name: str) -> Visitor:
        with self._lock:
            visitor = self._visitors.get(name)
            if visitor is None:
                self._forget(FORGET_AFTER_SECONDS)
                if len(self._visitors) >= MAX_VISITORS:
                    self._forget(ONLY_LOOKED_SECONDS, only_lookers=True)
                if len(self._visitors) >= MAX_VISITORS:
                    self._forget(MAKE_ROOM_AFTER_SECONDS)
                if len(self._visitors) >= MAX_VISITORS:
                    raise HTTPException(503, "Many people are trying Dubash. Come back soon.")
                settings = self._settings.model_copy(
                    update={"data_dir": self._settings.data_path / "visitors" / name}
                )
                create_tables(settings.database_path)
                manager = ConversationManager(
                    settings, self._guard, self._llm, self._speech, translator=self._translator
                )
                manager.watch()
                visitor = self._visitors[name] = Visitor(
                    settings,
                    manager,
                    make_assistant(
                        settings, manager, self._llm, self._search, self._speech, self._translator
                    ),
                )
            visitor.seen = self._clock()
            return visitor

    def tidy(self) -> None:
        """Deletes the data of people who left, also when nobody new comes."""
        with self._lock:
            self._forget(FORGET_AFTER_SECONDS)

    def _forget(self, quiet_seconds: float, only_lookers: bool = False) -> None:
        for name, visitor in list(self._visitors.items()):
            if only_lookers and visitor.asked:
                continue
            if self._clock() - visitor.seen > quiet_seconds and not visitor.manager.busy:
                visitor.manager.close()
                shutil.rmtree(visitor.settings.data_path, ignore_errors=True)
                del self._visitors[name]

    def count(self, what: str, name: str, address: str) -> None:
        """Refuse politely when a visitor has used up a day's share."""
        today = india_today().isoformat()
        with self._lock:
            if name in self._visitors:
                self._visitors[name].asked = True
            if what in ("talk", "deal"):
                # A visitor's own job, which may still be stopping, never blocks a change to it.
                running = sum(
                    visitor.manager.busy_alone
                    for other, visitor in self._visitors.items()
                    if other != name
                )
                if running >= MAX_TASKS_AT_ONCE:
                    raise Busy(
                        ahead=sum(
                            visitor.assistant.in_line
                            for other, visitor in self._visitors.items()
                            if other != name
                        )
                    )
            for who, limit in ((name, A_DAY[what]), (address, A_DAY[what] * SAME_ADDRESS)):
                if self._used[today, what, who] >= limit:
                    raise HTTPException(
                        429,
                        "You have reached today's limit for this free demo. Come back tomorrow.",
                    )
            if self._used[today, what, EVERYONE] >= FOR_ALL.get(what, float("inf")):
                raise HTTPException(
                    429, "Today's free searches are used up. You can still add suppliers yourself."
                )
            for who in (name, address, EVERYONE):
                self._used[today, what, who] += 1

    def close(self) -> None:
        for visitor in self._visitors.values():
            visitor.manager.close()
