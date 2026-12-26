"""Spending protection. Every paid request is estimated and checked before it is sent.

Prices are pay-as-you-go prices before GST, read on 22 December 2026.
There is one budget for each day in India time and one for the whole project. Both are
kept in the database, so restarting the server does not reset them.
"""

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sarvamai.core.api_error import ApiError

from .clock import india_day_start, now, to_text
from .config import Settings
from .db import connect, new_id, transaction


class SpendingRefused(Exception):
    """The request was not sent."""


class BudgetReached(SpendingRefused):
    pass


class VoiceDisabled(SpendingRefused):
    pass


class OutOfCredits(SpendingRefused):
    """Sarvam answered 402. Nothing paid may run until the server restarts."""


class NotConnected(Exception):
    """Sarvam refused before a conversation began, so it cost nothing."""


def _round_up(amount: int, per: int) -> int:
    return -(-amount // per)


def llm_paise(tokens_in: int, tokens_out: int) -> int:
    """Sarvam 105B: ₹10 in and ₹25 out for 1 million tokens."""
    return _round_up(tokens_in * 1000 + tokens_out * 2500, 1_000_000)


def bulbul_paise(characters: int) -> int:
    """Bulbul v4 Flash: ₹2 for 1,000 characters."""
    return _round_up(characters * 200, 1000)


def saaras_paise(seconds: int) -> int:
    """Saaras: ₹0.49 a minute."""
    return _round_up(seconds * 49, 60)


def translate_paise(characters: int) -> int:
    """Sarvam Translate: ₹2 for 1,000 characters."""
    return _round_up(characters * 200, 1000)


def document_paise(pages: int) -> int:
    """Document AI, Parse: ₹0.50 a page."""
    return pages * 50


def voice_agents_paise(seconds: int) -> int:
    """Voice Agents: ₹3.50 for each started minute."""
    return _round_up(seconds, 60) * 350


def phone_call_paise(seconds: int) -> int:
    """A real call: the agent, and ₹0.20 for each started 30 seconds of the line."""
    return voice_agents_paise(seconds) + _round_up(seconds, 30) * 20


@dataclass
class Charge:
    """One paid request. Call `settle` when the real usage is known."""

    estimated_paise: int
    units: str

    def settle(self, paise: int, units: str) -> None:
        self.estimated_paise = paise
        self.units = units


class CreditGuard:
    def __init__(
        self, database: Path, settings: Settings, clock: Callable[[], datetime] = now
    ) -> None:
        self._database = database
        self._settings = settings
        self._clock = clock
        self._out_of_credits = False

    @property
    def budget_paise(self) -> int:
        return self._settings.session_budget_rupees * 100

    def _spent(self, db: sqlite3.Connection) -> int:
        row = db.execute(
            "SELECT COALESCE(SUM(estimated_paise), 0) FROM credit_log WHERE created_at >= ?",
            (to_text(india_day_start(self._clock())),),
        ).fetchone()
        return row[0]

    @property
    def total_budget_paise(self) -> int:
        return self._settings.total_budget_rupees * 100

    @staticmethod
    def _spent_ever(db: sqlite3.Connection) -> int:
        return db.execute("SELECT COALESCE(SUM(estimated_paise), 0) FROM credit_log").fetchone()[0]

    def spent_total_paise(self) -> int:
        db = connect(self._database)
        try:
            return self._spent_ever(db)
        finally:
            db.close()

    def spent_today_paise(self) -> int:
        db = connect(self._database)
        try:
            return self._spent(db)
        finally:
            db.close()

    def _reserve(self, product: str, charge: Charge, conversation_id: str | None) -> str:
        if self._out_of_credits:
            raise OutOfCredits("The Sarvam balance is empty. Add credits, then restart.")
        if product == "voice_agents" and not self._settings.live_voice_enabled:
            raise VoiceDisabled("Live voice is off. Set LIVE_VOICE_ENABLED=true to allow it.")
        entry = new_id("credit")
        db = connect(self._database)
        try:
            with transaction(db):
                spent = self._spent(db)
                if spent + charge.estimated_paise > self.budget_paise:
                    raise BudgetReached(
                        f"This needs about {charge.estimated_paise} paise, and {spent} of "
                        f"{self.budget_paise} paise are already used today."
                    )
                total = self._spent_ever(db)
                if total + charge.estimated_paise > self.total_budget_paise:
                    raise BudgetReached(
                        f"This needs about {charge.estimated_paise} paise, and {total} of the"
                        f" project's {self.total_budget_paise} paise are already used."
                    )
                db.execute(
                    "INSERT INTO credit_log"
                    " (id, conversation_id, product, units, estimated_paise, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        entry,
                        conversation_id,
                        product,
                        charge.units,
                        charge.estimated_paise,
                        to_text(self._clock()),
                    ),
                )
        finally:
            db.close()
        return entry

    def _update(self, entry: str, charge: Charge) -> None:
        db = connect(self._database)
        try:
            db.execute(
                "UPDATE credit_log SET estimated_paise = ?, units = ?, settled = 1 WHERE id = ?",
                (charge.estimated_paise, charge.units, entry),
            )
        finally:
            db.close()

    @contextmanager
    def paid_request(
        self, product: str, paise: int, units: str, conversation_id: str | None = None
    ) -> Iterator[Charge]:
        """Reserve the cost first. If this raises before yielding, nothing was sent.

        A request that Sarvam rejects (4xx), or a conversation that never began, is
        recorded as free. After any other failure we cannot tell, so the reserved cost
        stays.
        """
        charge = Charge(paise, units)
        entry = self._reserve(product, charge, conversation_id)
        try:
            yield charge
        except NotConnected:
            self._update(entry, Charge(0, "never connected"))
            raise
        except ApiError as error:
            if error.status_code is not None and 400 <= error.status_code < 500:
                self._update(entry, Charge(0, f"rejected with {error.status_code}"))
            if error.status_code == 402:
                self._out_of_credits = True
                raise OutOfCredits("The Sarvam balance is empty.") from error
            raise
        self._update(entry, charge)
