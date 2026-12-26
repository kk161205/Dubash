"""What Dubash remembers about each person: language, best time and last price."""

import sqlite3

from ..clock import now, to_text
from ..db import new_id


def find_or_add(db: sqlite3.Connection, name: str, language: str | None) -> str:
    """A person is known by name. A remembered language wins over the one in the file."""
    row = db.execute(
        "SELECT id, preferred_language FROM contacts"
        " WHERE name = ? COLLATE NOCASE AND phone IS NULL",
        (name,),
    ).fetchone()
    if row is None:
        contact_id = new_id("contact")
        db.execute(
            "INSERT INTO contacts (id, name, preferred_language) VALUES (?, ?, ?)",
            (contact_id, name, language),
        )
        return contact_id
    if row["preferred_language"] is None:
        db.execute("UPDATE contacts SET preferred_language = ? WHERE id = ?", (language, row["id"]))
    return row["id"]


def find_or_add_shop(
    db: sqlite3.Connection, name: str, phone: str, language: str | None = None
) -> str:
    """A real shop is known by its number, so it never shares a practice supplier's memory."""
    row = db.execute("SELECT id FROM contacts WHERE phone = ?", (phone,)).fetchone()
    if row:
        return row["id"]
    contact_id = new_id("contact")
    db.execute(
        "INSERT INTO contacts (id, name, phone, preferred_language) VALUES (?, ?, ?, ?)",
        (contact_id, name, phone, language),
    )
    return contact_id


def remember(db: sqlite3.Connection, conversation_id: str) -> None:
    """Learn from a finished conversation. A person who refused recording is left alone."""
    row = db.execute(
        "SELECT contact_id, outcome FROM conversations WHERE id = ?", (conversation_id,)
    ).fetchone()
    if row["outcome"] == "recording_refused":
        return
    language = db.execute(
        "SELECT language FROM turns WHERE conversation_id = ? AND speaker = 'supplier'"
        " GROUP BY language ORDER BY SUM(LENGTH(text)) DESC LIMIT 1",
        (conversation_id,),
    ).fetchone()
    price = db.execute(
        "SELECT price_paise FROM offers WHERE conversation_id = ? AND valid = 1 AND confirmed = 1",
        (conversation_id,),
    ).fetchone()
    db.execute(
        "UPDATE contacts SET preferred_language = COALESCE(?, preferred_language),"
        " last_price_paise = COALESCE(?, last_price_paise), last_spoken_at = ? WHERE id = ?",
        (
            language["language"] if language else None,
            price["price_paise"] if price else None,
            to_text(now()),
            row["contact_id"],
        ),
    )
