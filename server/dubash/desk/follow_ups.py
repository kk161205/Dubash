"""Remembers "call me at 4", so that Dubash goes back without being told.

Code reads the time. A supplier's words never decide anything else.
"""

import re
import sqlite3
import unicodedata
from datetime import date, datetime, time, timedelta

from ..clock import INDIA, now, spoken_time, to_text
from ..db import new_id
from ..planner.days import COUNT, COUNTS, WEEKDAYS

# After a restart, a call that is later than this is not made. The user sees that it was missed.
TOO_LATE = timedelta(hours=1)
# When only a day or a part of the day was said.
MORNING, NOON, EVENING, NIGHT = time(11), time(13), time(18), time(20)

HALF_HOUR = re.compile(r"\bhalf an hour\b|\baadhe? ghant[ae]\b|आधे? घंटे|आधा घंटा", re.IGNORECASE)
IN_A_WHILE = re.compile(
    rf"(?:\ban\b|{COUNT})\s*(?:(hours?|hrs?|ghant[ae]|घंट\S*)|(?:min|मिनट))", re.I
)
CLOCK = re.compile(
    r"(?<![\d₹])(\d{1,2})(?:[:.](\d{2}))?\s*(?:(a\.?m\b|p\.?m\b)|o'?clock|baje|बजे|(?=\W|$))",
    re.IGNORECASE,
)
WORD_CLOCK = re.compile(rf"{COUNT}\s*(?:o'?clock|baje|बजे)", re.IGNORECASE)
PARTS = (
    (re.compile(r"\bmorning\b|\bsubah\b|सुबह", re.IGNORECASE), MORNING),
    (re.compile(r"\b(?:noon|afternoon|dopahar)\b|दोपहर", re.IGNORECASE), NOON),
    (re.compile(r"\b(?:evening|shaam|sham)\b|(?<![\u0900-\u0963])शाम", re.IGNORECASE), EVENING),
    (re.compile(r"\b(?:night|tonight|raat)\b|(?<![\u0900-\u0963])रात", re.IGNORECASE), NIGHT),
)
TODAY = re.compile(r"\b(?:today|aaj|tonight)\b|(?<![\u0900-\u0963])आज", re.IGNORECASE)
TOMORROW = re.compile(r"\b(?:tomorrow|kal)\b|(?<![\u0900-\u0963])कल", re.IGNORECASE)
AFTER_TOMORROW = re.compile(r"\bday after tomorrow\b|\bparson\b|परसों", re.IGNORECASE)

ABOUT_CALLING = re.compile(r"\b(?:call|phone|ring|later|after)\b|कॉल|फ़ोन|फोन|बाद", re.IGNORECASE)
PROMISES_CALL = re.compile(
    r"(?:\bwill\b|\bI'll\b|\bshall\b)[^.?!]*\b(?:call|phone|ring|contact)\b"
    r"|(?:\bcall\b|\bphone\b|कॉल|फ़ोन|फोन|बात|संपर्क) (?:कर(?:ता|ती|ते|ूँगा|ूंगा|ूँगी|ूंगी|ेंगे)|लगा)",
    re.IGNORECASE,
)


def _day(words: str, today: date) -> date | None:
    if AFTER_TOMORROW.search(words):
        return today + timedelta(days=2)
    if TOMORROW.search(words):
        return today + timedelta(days=1)
    for weekday, names in enumerate(WEEKDAYS):
        if re.search(names, words, re.IGNORECASE):
            return today + timedelta(days=(weekday - today.weekday() - 1) % 7 + 1)
    return today if TODAY.search(words) else None


def _clock(words: str) -> time | None:
    part = next((usual for pattern, usual in PARTS if pattern.search(words)), None)
    found = CLOCK.search(words)
    if found:
        hour, minute = int(found[1]), int(found[2] or 0)
        half = (found[3] or "").lower().replace(".", "")
    elif found := WORD_CLOCK.search(words):
        hour, minute, half = COUNTS.get(found[1].lower(), 0), 0, ""
    else:
        return part
    if hour > 23 or minute > 59 or (hour == 0 and not found[0].startswith("0")):
        return None
    if half:
        hour = hour % 12 + (12 if half == "pm" else 0)
    elif hour < 12 and part in (NOON, EVENING, NIGHT):
        # "दोपहर 11 बजे" stays 11 in the morning.
        hour += 12 if part != NOON or hour < 6 else 0
    elif 1 <= hour <= 8 and part is None:
        # Shops are open then, so "at 4" is in the afternoon.
        hour += 12
    return time(hour, minute)


def read_time(words: str, moment: datetime) -> datetime | None:
    """The next moment that "कल सुबह 11 बजे" or "in ten minutes" can mean, or None."""
    words = unicodedata.normalize("NFC", words)
    if HALF_HOUR.search(words):
        return moment + timedelta(minutes=30)
    if found := IN_A_WHILE.search(words):
        said = (found[1] or "1").lower()
        count = int(said) if said.isdecimal() else COUNTS[said]
        return moment + (timedelta(hours=count) if found[2] else timedelta(minutes=count))
    local = moment.astimezone(INDIA)
    day, clock = _day(words, local.date()), _clock(words)
    if day is None and clock is None:
        return None
    due = datetime.combine(day or local.date(), clock or MORNING, INDIA)
    if due <= local:
        if day is not None:
            return None
        due += timedelta(days=1)
    return due


def plan_follow_up(db: sqlite3.Connection, conversation: sqlite3.Row, words: str) -> bool:
    """Call inside a transaction. A newer time replaces the older one."""
    due = read_time(words, now())
    task = db.execute(
        "SELECT needed_by FROM tasks WHERE id = ?", (conversation["task_id"],)
    ).fetchone()
    if due is None or due.astimezone(INDIA).date().isoformat() > task["needed_by"]:
        return False
    db.execute(
        "UPDATE follow_ups SET state = 'dropped'"
        " WHERE task_id = ? AND contact_id = ? AND state = 'waiting'",
        (conversation["task_id"], conversation["contact_id"]),
    )
    db.execute(
        "INSERT INTO follow_ups (id, task_id, contact_id, session_type, due_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (
            new_id("follow"),
            conversation["task_id"],
            conversation["contact_id"],
            conversation["session_type"],
            to_text(due),
        ),
    )
    return True


def promised_time(db: sqlite3.Connection, conversation_id: str) -> str | None:
    """The words with the time for which Dubash promised a call, or None."""
    asked = ""
    promised = None
    for turn in db.execute(
        "SELECT speaker, heard_text FROM turns WHERE conversation_id = ? ORDER BY start_ms, rowid",
        (conversation_id,),
    ):
        for sentence in re.split(r"(?<=[.।!?])", turn["heard_text"] or ""):
            if turn["speaker"] == "supplier":
                if ABOUT_CALLING.search(sentence) and read_time(sentence, now()):
                    asked = sentence
            elif PROMISES_CALL.search(sentence) and "?" not in sentence:
                promised = sentence if read_time(sentence, now()) else asked
    return promised or None


def keep_promise(db: sqlite3.Connection, conversation_id: str) -> bool:
    """Dubash can say "I will call in five minutes" and forget its tool. Then code plans the call.

    Call inside a transaction, after the conversation was saved.
    """
    conversation = db.execute(
        "SELECT * FROM conversations WHERE id = ?", (conversation_id,)
    ).fetchone()
    if conversation["kind"] != "quote" or conversation["outcome"] == "recording_refused":
        return False
    if db.execute(
        "SELECT 1 FROM offers WHERE conversation_id = ? AND valid = 1 AND confirmed = 1",
        (conversation_id,),
    ).fetchone() or next_call(db, conversation["task_id"], conversation["contact_id"]):
        return False
    promised = promised_time(db, conversation_id)
    if not promised or not plan_follow_up(db, conversation, promised):
        return False
    due = next_call(db, conversation["task_id"], conversation["contact_id"])
    db.execute(
        "UPDATE contacts SET best_time = ? WHERE id = ?",
        (spoken_time(due), conversation["contact_id"]),
    )
    return True


def due_follow_ups(db: sqlite3.Connection, moment: datetime) -> list[sqlite3.Row]:
    """Those to make now. A task that is still talking or confirming comes later."""
    db.execute(
        "UPDATE follow_ups SET state = 'missed' WHERE state = 'waiting' AND due_at < ?",
        (to_text(moment - TOO_LATE),),
    )
    return db.execute(
        "SELECT follow_ups.*, task_contacts.card_id FROM follow_ups"
        " JOIN tasks ON tasks.id = follow_ups.task_id"
        " JOIN task_contacts ON task_contacts.task_id = follow_ups.task_id"
        " AND task_contacts.contact_id = follow_ups.contact_id"
        " WHERE follow_ups.state = 'waiting' AND due_at <= ?"
        " AND tasks.state IN ('AwaitingDealApproval', 'NoGoodOffer') ORDER BY due_at",
        (to_text(moment),),
    ).fetchall()


def next_call(db: sqlite3.Connection, task_id: str, contact_id: str) -> datetime | None:
    row = db.execute(
        "SELECT due_at FROM follow_ups WHERE task_id = ? AND contact_id = ? AND state = 'waiting'",
        (task_id, contact_id),
    ).fetchone()
    return datetime.fromisoformat(row["due_at"]) if row else None
