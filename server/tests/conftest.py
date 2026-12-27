import json
import socket
import sqlite3
from collections.abc import Callable
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from dubash.api.tools import conversation_token
from dubash.clock import now, to_text
from dubash.config import Settings
from dubash.db import connect, create_tables, new_id
from dubash.main import create_app
from dubash.suppliers import market

SECRET = "test-secret"
LIMIT_PAISE = 70000
NEEDED_BY = "2027-01-01"
TODAY = date(2026, 12, 25)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Free tests must never reach Sarvam, or anything else."""
    real_connect = socket.socket.connect

    def local_only(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in (
            "127.0.0.1",
            "::1",
        ):
            raise AssertionError(f"A free test tried to reach {address}")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", local_only)
    real_lookup = socket.getaddrinfo

    def look_up(host, *args, **options):
        if host != "127.0.0.1":
            pytest.fail(f"A free test looked up {host}")
        return real_lookup(host, *args, **options)

    monkeypatch.setattr(socket, "getaddrinfo", look_up)


@pytest.fixture(autouse=True)
def no_known_prices():
    """Usual prices stay for a day, so one test would change the next."""
    market._known.clear()


@pytest.fixture(autouse=True)
def fixed_day(monkeypatch):
    """The dates in these tests must not go out of date."""
    for module in ("api.tools", "api.tasks", "desk.brief", "desk.offers"):
        monkeypatch.setattr(f"dubash.{module}.india_today", lambda: TODAY)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(_env_file=None, data_dir=tmp_path, tool_shared_secret=SECRET)


@pytest.fixture
def db(settings: Settings):
    create_tables(settings.database_path)
    connection = connect(settings.database_path)
    yield connection
    connection.close()


@pytest.fixture
def api(settings: Settings, db: sqlite3.Connection):
    def add_token(request: httpx.Request) -> httpx.Request:
        if request.url.path.startswith("/tools/") and "X-Dubash-Token" not in request.headers:
            conversation = json.loads(request.content).get("conversation_id", "")
            request.headers["X-Dubash-Token"] = conversation_token(settings, conversation)
        return request

    with TestClient(create_app(settings), "http://localhost") as client:
        client.auth = add_token
        yield client


@pytest.fixture
def task(db: sqlite3.Connection) -> str:
    task_id = new_id("task")
    db.execute(
        "INSERT INTO tasks (id, state, user_name, user_language, item, quantity, needed_by,"
        " max_price_paise, shareable_facts, created_at)"
        " VALUES (?, 'Talking', 'the user', 'Hindi', 'chairs', 50, ?, ?, ?, ?)",
        (task_id, NEEDED_BY, LIMIT_PAISE, json.dumps(["Delivery to the shop"]), to_text(now())),
    )
    return task_id


@pytest.fixture
def new_talk(db: sqlite3.Connection, task: str) -> Callable[[str], str]:
    def make(name: str, terms: bool = True) -> str:
        contact, conversation = new_id("contact"), new_id("conv")
        db.execute("INSERT INTO contacts (id, name) VALUES (?, ?)", (contact, name))
        db.execute(
            "INSERT INTO conversations"
            " (id, task_id, contact_id, kind, session_type, state, started_at)"
            " VALUES (?, ?, ?, 'quote', 'replay', 'live', ?)",
            (conversation, task, contact, to_text(now())),
        )
        if terms:
            # Most tests are about the price, so GST and delivery are settled already.
            settled = json.dumps({"gst": "included", "delivery": "included"})
            db.execute("INSERT INTO offer_terms VALUES (?, ?)", (conversation, settled))
        return conversation

    return make


@pytest.fixture
def say_offer(api: TestClient) -> Callable[..., dict]:
    """Send one `record_offer`. The call length grows, as it does in a real call."""
    seconds = iter(range(1, 10_000))

    def send(conversation: str, price: object, **values: object) -> dict:
        body = {
            "conversation_id": conversation,
            "call_length": next(seconds),
            "price_rupees": price,
            "quantity": 50,
            "delivery_date": NEEDED_BY,
            "original_words": "Yes, that is right. It is my last price.",
            **values,
        }
        reply = api.post("/tools/record_offer", json=body)
        assert reply.status_code == 200, reply.text
        return reply.json()

    return send


@pytest.fixture
def confirmed_offer(say_offer) -> Callable[..., dict]:
    """The supplier says its last price, Dubash repeats it, and the supplier says yes."""

    def send(conversation: str, price: object, **values: object) -> dict:
        values = {"final": True, **values}
        words = f"₹{price} is my last price, by 1 January"
        move = say_offer(conversation, price, **{"original_words": words, **values})["move"]
        while move in ("MENTION_RIVAL", "ASK_TERMS", "ASK_DETAILS"):
            move = say_offer(conversation, price, **values)["move"]
        assert move == "REPEAT_BACK"
        return say_offer(conversation, price, confirmed=True, **values)

    return send
