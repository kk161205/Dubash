"""Saves what happened in a conversation, for every kind of session."""

import re
import sqlite3
from collections.abc import Iterable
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
    # None for a real phone call, because Sarvam does not say when each sentence began.
    start_ms: int | None
    end_ms: int | None
    language: str | None = None
    interrupted: bool = False


# Hindi typed in English letters. Two such words in one reply are enough.
ROMAN_HINDI = re.compile(
    r"\b(?:hai|hain|hoon|haan|nahi|nahin|kya|aap|aapka|aapke|aapko|mera|mere|mujhe|main|yeh|"
    r"ka|ki|ke|ko|se|mein|kar|raha|rahi|sakte|sakta|bilkul|sahi|theek|dhanyavaad|namaste|chahiye|liye|unse|unko|dobara|pucho|puchho|poocho|karo"
    r"|kitn[aei]|batao|bolo|lagega|milega|hoga|kal|wal[aei]|zyada|ek|milegi|lagegi|dunga|doonga|denge|deta|dete|hum|tak|bhi|abhi|jao|lelo|bhai|khud|kam|lena|lo|lete|chalo|pakka|sau|hazaa?r|din|saal|chaar|paanch|paas|sakenge|ho|gaya|mang\w*|rupaye|theek"
    r"|alag|sab|laga|lagta|parso|jana|jayega|jayegi|rahega|shamil|accha|acha|thoda|nahin|chalega|sirf|wahi|yahi|hoon"
    r"|loge|doge|karoge|padega|padegi|dena|diya|milta|milti|bechte|aayega|paisa|paise|rakho|dekho|matlab|saath|sath|aur|bhej\w*|hisaab|samet|muft)\b",
    re.IGNORECASE,
)


# These are also English words, so one of them alone proves nothing.
IN_BOTH = {"main", "hum", "mere", "se", "ki", "ka", "ke", "ko"}
ONLY_ENGLISH = re.compile(
    r"\b(?:the|is|are|was|we|you|i|it|will|can|could|would|for|that|this|of|to|my|your|have|has|not"
    r"|yes|no|and|with|if|at|in|on|do|does|what|which|how|tell|give|please|each|by|be|need|want)\b",
    re.IGNORECASE,
)


# One of these alone also stands in a Hindi sentence: "480 each", "delivery to hai".
PROVES_LITTLE = {"to", "do", "in", "on", "at", "by", "if", "no", "each", "be", "has", "for"}


def clearly_english(text: str) -> bool:
    """Without such a sign, a line goes on in the language of the talk."""
    found = [word.lower() for word in ONLY_ENGLISH.findall(text)]
    hindi = [word for word in ROMAN_HINDI.findall(text) if word.lower() not in IN_BOTH]
    strong = [word for word in found if word not in PROVES_LITTLE]
    return bool(strong or len(found) > 1) and len(found) > len(hindi)


def language_of(text: str) -> str:
    """The language of the sentence itself, for the two demo languages.

    "50 पीस Tuesday तक deliver हो जाएँगे" is Hindi with borrowed words, so words are counted,
    and an English word weighs half as much.
    """
    if len(ROMAN_HINDI.findall(text)) >= 2:
        return "Hindi"
    clear = [word for word in ROMAN_HINDI.findall(text) if word.lower() not in IN_BOTH]
    if clear and not ONLY_ENGLISH.search(text):
        return "Hindi"
    hindi = len(re.findall(r"[\u0900-\u0963]+", text))
    english = len(re.findall(r"[A-Za-z][A-Za-z']*", text))
    return "Hindi" if hindi and hindi * 2 >= english else "English"


def language_in_talk(words: str, earlier: Iterable[str]) -> str:
    """ "495 final" shows no language, so the talk goes on as before."""
    if re.search(r"[\u0900-\u0963]", words) or clearly_english(words):
        return language_of(words)
    if language_of(words) == "Hindi":
        return "Hindi"
    for before in reversed(list(earlier)):
        if clearly_english(before) or language_of(before) == "Hindi":
            return language_of(before)
    return "English"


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
