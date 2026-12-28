"""A chore that the user wants done, checked and saved. The app and the form both use this."""

import json
import sqlite3
from dataclasses import asdict
from datetime import date
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from .clock import now, to_text
from .conversations.manager import MAX_AT_ONCE
from .db import new_id, transaction
from .desk.jobs import Kind
from .desk.terms import Needs
from .finder.suppliers import MOST_SUPPLIERS
from .languages import UserLanguage
from .memory import find_or_add
from .money import rupees_to_paise
from .planner.plan import Offered, mentions_price
from .refused import refusal, refused_kind

# Who plays the people that Dubash talks to.
CARDS: dict[str, str] = {"buy": "supplier", "repair": "repair"}


# The user named no highest price. Every offer is then theirs to judge.
NO_LIMIT_PAISE = 10**11


class Busy(HTTPException):
    """Too many jobs run at this moment. The assistant waits for its turn."""

    def __init__(self, ahead: int = 0) -> None:
        self.ahead = ahead
        super().__init__(429, "Dubash is busy for others. Try again in a minute.")


class TaskRefused(Exception):
    """The text is shown to the user."""


class Supplier(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    language: Literal["Hindi", "English"] | None = None


class Shop(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    phone: str = Field(pattern=r"^\+91[1-9]\d{9}$")
    area: str | None = Field(default=None, max_length=120)
    source: str = Field(pattern=r"^https?://", max_length=2000)


class NewTask(BaseModel):
    user_name: str = Field(min_length=1, max_length=80)
    user_language: UserLanguage
    job: Kind = "buy"
    item: str = Field(min_length=1, max_length=100)
    quantity: int = Field(gt=0, le=1_000_000)
    needed_by: date
    # None if the user would rather see the prices first.
    max_price_rupees: str | None
    needs: Needs = Needs()
    can_offer: list[Offered] = Field(default=[], max_length=3)
    shareable_facts: list[Annotated[str, Field(max_length=200)]] = Field(default=[], max_length=10)
    # Played by an AI. Without them, the task is only for real shops.
    suppliers: list[Supplier] = Field(default=[], max_length=MAX_AT_ONCE)
    shops: list[Shop] = Field(default=[], max_length=MOST_SUPPLIERS)


def add_shops(db: sqlite3.Connection, task_id: str, shops: list[Shop]) -> None:
    db.executemany(
        "INSERT INTO shops VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (new_id("shop"), task_id, position, one.name, one.phone, one.area, one.source)
            for position, one in enumerate(shops, start=1)
        ],
    )


def add_task(db: sqlite3.Connection, task: NewTask) -> str:
    if not (task.suppliers or task.shops):
        raise TaskRefused("Add at least one supplier.")
    if kind := refused_kind(task.item):
        raise TaskRefused(refusal(kind)[0])
    limit = NO_LIMIT_PAISE
    if task.max_price_rupees is not None:
        limit = rupees_to_paise(task.max_price_rupees)
    if limit is None:
        raise TaskRefused("The highest price is not a clear amount.")
    shared = [task.item, task.user_name, *task.shareable_facts]
    shared += [supplier.name for supplier in (*task.suppliers, *task.shops)]
    if any(mentions_price(text, limit) for text in shared):
        raise TaskRefused(
            "Your highest price also stands in the details, and the"
            " suppliers hear those. Please say it again without the price there."
        )
    names = {supplier.name.strip().lower() for supplier in task.suppliers}
    if len(names) != len(task.suppliers) or "" in names:
        raise TaskRefused("Each supplier needs a different name.")
    task_id = new_id("task")
    with transaction(db):
        db.execute(
            "INSERT INTO tasks (id, state, user_name, user_language, item, quantity, needed_by,"
            " max_price_paise, shareable_facts, created_at, job, needs, can_offer)"
            " VALUES (?, 'AwaitingPlanApproval', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                task_id,
                task.user_name,
                task.user_language,
                task.item,
                1 if task.job == "repair" else task.quantity,
                task.needed_by.isoformat(),
                limit,
                json.dumps(task.shareable_facts),
                to_text(now()),
                task.job,
                json.dumps(asdict(task.needs), ensure_ascii=False),
                json.dumps(task.can_offer),
            ),
        )
        for position, supplier in enumerate(task.suppliers, start=1):
            contact = find_or_add(db, supplier.name.strip(), supplier.language)
            db.execute(
                "INSERT INTO task_contacts VALUES (?, ?, ?, ?)",
                (task_id, contact, position, f"{CARDS[task.job]}_{position}"),
            )
        add_shops(db, task_id, task.shops)
    return task_id
