"""Saves what happened in a conversation, for every kind of session."""

import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path

from ..clock import now, to_text
from ..config import Settings
from ..db import connect, new_id, transaction


@dataclass
class Turn:
    speaker: str
    text: str
    heard_text: str
    start_ms: int
    end_ms: int
    language: str | None = None
    interrupted: bool = False


def language_of(text: str) -> str:
    """Hindi if most letters are Devanagari. Enough for the two demo languages."""
    letters = [letter for letter in text if letter.isalpha()]
    hindi = sum("\u0900" <= letter <= "\u097f" for letter in letters)
    return "Hindi" if letters and hindi * 2 >= len(letters) else "English"


def outcome_of(settings: Settings, conversation_id: str) -> str | None:
    db = connect(settings.database_path)
    try:
        return db.execute(
            "SELECT outcome FROM conversations WHERE id = ?", (conversation_id,)
        ).fetchone()[0]
    finally:
        db.close()


def save_conversation(
    settings: Settings,
    conversation_id: str,
    turns: list[Turn],
    *,
    ended_well: bool,
    interaction_id: str | None = None,
    recording: Path | None = None,
) -> None:
    """After a refusal to be recorded, nothing is kept and the audio is deleted."""
    if outcome_of(settings, conversation_id) == "recording_refused":
        if recording:
            recording.unlink(missing_ok=True)
        return
    kept = recording.relative_to(settings.data_path).as_posix() if recording else None
    if recording and not recording.exists():
        kept = None
    db = connect(settings.database_path)
    try:
        with transaction(db):
            _save(db, conversation_id, turns, ended_well, interaction_id, kept)
    finally:
        db.close()


def _save(
    db: sqlite3.Connection,
    conversation_id: str,
    turns: list[Turn],
    ended_well: bool,
    interaction_id: str | None,
    recording: str | None,
) -> None:
    db.execute(
        "UPDATE conversations SET sarvam_interaction_id = ?, recording_path = ?,"
        " ended_at = COALESCE(ended_at, ?),"
        " state = CASE state WHEN 'live' THEN ? ELSE state END WHERE id = ?",
        (
            interaction_id,
            recording,
            to_text(now()),
            "finished" if ended_well else "interrupted",
            conversation_id,
        ),
    )
    db.executemany(
        "INSERT INTO turns (id, conversation_id, speaker, language, text, heard_text,"
        " start_ms, end_ms, interrupted) VALUES (:id, :conversation_id, :speaker,"
        " :language, :text, :heard_text, :start_ms, :end_ms, :interrupted)",
        [
            {"id": new_id("turn"), "conversation_id": conversation_id, **asdict(turn)}
            for turn in turns
        ],
    )
