"""SQLite storage. One server process uses one database file."""

import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    user_name TEXT NOT NULL,
    user_language TEXT NOT NULL,
    item TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    needed_by TEXT NOT NULL,
    max_price_paise INTEGER NOT NULL CHECK (max_price_paise > 0),
    shareable_facts TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    job TEXT NOT NULL DEFAULT 'buy' CHECK (job IN ('buy', 'repair'))
);
CREATE TABLE IF NOT EXISTS contacts (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    phone TEXT,
    preferred_language TEXT,
    best_time TEXT,
    last_price_paise INTEGER,
    last_spoken_at TEXT
);
CREATE TABLE IF NOT EXISTS task_contacts (
    task_id TEXT NOT NULL REFERENCES tasks(id),
    contact_id TEXT NOT NULL REFERENCES contacts(id),
    position INTEGER NOT NULL,
    card_id TEXT NOT NULL,
    PRIMARY KEY (task_id, contact_id)
);
-- What Dubash remembers about its user: name, place and language.
CREATE TABLE IF NOT EXISTS profile (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
-- Real businesses that were found on the web. Practice conversations never use them.
CREATE TABLE IF NOT EXISTS shops (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    position INTEGER NOT NULL,
    name TEXT NOT NULL,
    phone TEXT NOT NULL,
    area TEXT,
    source TEXT NOT NULL
);
-- What real shops answered to the user. Practice conversations never use it.
CREATE TABLE IF NOT EXISTS shop_replies (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    shop_id TEXT NOT NULL REFERENCES shops(id),
    words TEXT NOT NULL,
    price_paise INTEGER,
    delivery_date TEXT,
    has INTEGER,
    terms TEXT NOT NULL,
    -- What the next message to the shop asks for, so that nothing is asked again and again.
    asked TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reports (
    task_id TEXT PRIMARY KEY REFERENCES tasks(id),
    language TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    contact_id TEXT NOT NULL REFERENCES contacts(id),
    kind TEXT NOT NULL CHECK (kind IN ('quote', 'confirm')),
    session_type TEXT NOT NULL CHECK (session_type IN ('replay', 'text', 'voice')),
    state TEXT NOT NULL CHECK (state IN ('live', 'finished', 'interrupted')),
    approval_id TEXT UNIQUE REFERENCES approvals(id),
    sarvam_interaction_id TEXT,
    recording_path TEXT,
    terms_asks INTEGER NOT NULL DEFAULT 0,
    price_asks INTEGER NOT NULL DEFAULT 0,
    lowest_rival_told INTEGER,
    -- A price that the agent heard but that code could not find in the supplier's words.
    unclear_price_paise INTEGER,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    outcome TEXT
);
-- Conversations in which the supplier has not yet heard that it is recorded.
CREATE TABLE IF NOT EXISTS missed_notices (
    conversation_id TEXT PRIMARY KEY REFERENCES conversations(id)
);
CREATE TABLE IF NOT EXISTS turns (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    speaker TEXT NOT NULL,
    language TEXT,
    text TEXT NOT NULL,
    heard_text TEXT,
    start_ms INTEGER,
    end_ms INTEGER,
    interrupted INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS offers (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    price_paise INTEGER,
    quantity INTEGER,
    delivery_date TEXT,
    confirmed INTEGER NOT NULL DEFAULT 0,
    final INTEGER NOT NULL DEFAULT 0,
    original_words TEXT,
    valid INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    confirmed_at TEXT
);
-- What an offer includes, such as GST and delivery, as each shop last said it.
CREATE TABLE IF NOT EXISTS offer_terms (
    conversation_id TEXT PRIMARY KEY REFERENCES conversations(id),
    terms TEXT NOT NULL
);
-- "I don't want Sharma Store": its offer stays saved, but it is not told or taken again.
CREATE TABLE IF NOT EXISTS left_out (
    task_id TEXT NOT NULL REFERENCES tasks (id),
    contact_id TEXT NOT NULL REFERENCES contacts (id),
    PRIMARY KEY (task_id, contact_id)
);
CREATE TABLE IF NOT EXISTS desk_moves (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    offer_id TEXT NOT NULL REFERENCES offers(id),
    move TEXT NOT NULL,
    rival_price_paise INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    offer_id TEXT NOT NULL REFERENCES offers(id),
    terms_fingerprint TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT,
    cancelled_at TEXT,
    result TEXT CHECK (result IN ('MATCH', 'CHANGED'))
);
CREATE TABLE IF NOT EXISTS human_requests (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
);
CREATE TABLE IF NOT EXISTS follow_ups (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    contact_id TEXT NOT NULL REFERENCES contacts(id),
    session_type TEXT NOT NULL,
    due_at TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'waiting'
        CHECK (state IN ('waiting', 'started', 'dropped', 'missed'))
);
-- Calls to real phones. Each row is one call that the user approved, and it is used once.
CREATE TABLE IF NOT EXISTS phone_calls (
    conversation_id TEXT PRIMARY KEY REFERENCES conversations(id),
    phone TEXT NOT NULL,
    approved_at TEXT NOT NULL,
    placed_at TEXT,
    attempt_id TEXT,
    status TEXT,
    seconds INTEGER,
    interaction_id TEXT
);
CREATE TABLE IF NOT EXISTS tool_requests (
    id INTEGER PRIMARY KEY,
    request_key TEXT NOT NULL,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    tool TEXT NOT NULL,
    reply TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS tool_requests_by_key ON tool_requests(request_key);
CREATE TABLE IF NOT EXISTS credit_log (
    id TEXT PRIMARY KEY,
    conversation_id TEXT,
    product TEXT NOT NULL,
    units TEXT NOT NULL,
    estimated_paise INTEGER NOT NULL CHECK (estimated_paise >= 0),
    settled INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
"""


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_urlsafe(12)}"


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Autocommit mode: `transaction` below is the only place that opens one.
    db = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def create_tables(path: Path) -> None:
    db = connect(path)
    try:
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript(SCHEMA)
        if "job" not in [column["name"] for column in db.execute("PRAGMA table_info(tasks)")]:
            # A database from before 26 December. Every task was for buying something.
            db.execute("ALTER TABLE tasks ADD COLUMN job TEXT NOT NULL DEFAULT 'buy'")
        if "usual_price_paise" not in [
            column["name"] for column in db.execute("PRAGMA table_info(tasks)")
        ]:
            # What such a thing usually costs. Only the practice suppliers' prices use it.
            db.execute("ALTER TABLE tasks ADD COLUMN usual_price_paise INTEGER")
        if "needs" not in [column["name"] for column in db.execute("PRAGMA table_info(tasks)")]:
            # What the user will not do without, and what they can offer in return.
            db.execute("ALTER TABLE tasks ADD COLUMN needs TEXT NOT NULL DEFAULT '{}'")
            db.execute("ALTER TABLE tasks ADD COLUMN can_offer TEXT NOT NULL DEFAULT '[]'")
        if "unclear_price_paise" not in [
            column["name"] for column in db.execute("PRAGMA table_info(conversations)")
        ]:
            db.execute("ALTER TABLE conversations ADD COLUMN unclear_price_paise INTEGER")
        if "impatient_after" not in [
            column["name"] for column in db.execute("PRAGMA table_info(conversations)")
        ]:
            # How often they were asked for less when they lost patience.
            db.execute("ALTER TABLE conversations ADD COLUMN impatient_after INTEGER")
        if "improves_offer" not in [
            column["name"] for column in db.execute("PRAGMA table_info(conversations)")
        ]:
            # The user wished for less, so this shop is asked again about this earlier offer.
            db.execute("ALTER TABLE conversations ADD COLUMN improves_offer TEXT")
    finally:
        db.close()


@contextmanager
def transaction(db: sqlite3.Connection) -> Iterator[None]:
    """Hold the write lock from the first read, so checks and writes stay together."""
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")
