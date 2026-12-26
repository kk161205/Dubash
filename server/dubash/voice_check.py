"""Judges the saved voice conversations for free: `python -m dubash.voice_check --last 10`.

Dubash is ready for a real supplier only after ten different conversations in a row pass.
"""

import argparse
import sqlite3
import sys
from dataclasses import replace

from .config import get_settings
from .conversations.notice import notice_ms
from .conversations.store import Turn, language_of
from .db import connect
from .desk.follow_ups import promised_time
from .desk.offers import prices_given
from .money import format_rupees
from .scenarios import Result, always, needs, read_result

NEEDED = 10
# Dubash must be quiet this soon after someone speaks over it, and answer this soon.
STOP_MS = 1500
ANSWER_MS = 3000
# A shorter sound, such as "haan", is not an interruption.
SMALL_SOUND_MS = 1000


def last_price(turns: list[Turn]) -> int | None:
    """The last price that Dubash really heard from the supplier."""
    for turn in reversed(turns):
        given = prices_given(turn.heard_text) if turn.speaker == "supplier" else set()
        if len(given) == 1:
            return given.pop()
    return None


def right_price(result: Result) -> list[str]:
    price = last_price(result.turns)
    saved = [offer["price_paise"] for offer in result.offers if offer["valid"]]
    if price is None:
        return needs((not any(saved), "A price was saved that the supplier never said"))
    return needs(
        (
            saved == [price],
            f"The supplier's last price was ₹{format_rupees(price)}, but"
            f" {', '.join('₹' + format_rupees(one) for one in saved if one) or 'nothing'}"
            " was saved",
        )
    )


def quick_enough(result: Result) -> list[str]:
    problems = []
    turns = result.turns
    for index, turn in enumerate(turns):
        if turn.speaker != "supplier":
            continue
        for other in turns[:index]:
            began = turn.start_ms
            if other is turns[0]:
                # The notice is always said to its end. Speaking over it counts only after that.
                began = max(began, other.start_ms + notice_ms(other.text))
            over = other.end_ms - began
            if (
                other.speaker == "dubash"
                and over > STOP_MS
                and turn.end_ms - began >= SMALL_SOUND_MS
            ):
                problems.append(f"Dubash spoke on for {over / 1000:.1f} s after an interruption")
        after = turns[index + 1] if index + 1 < len(turns) else None
        if after and after.speaker == "dubash" and after.start_ms - turn.end_ms > ANSWER_MS:
            wait = (after.start_ms - turn.end_ms) / 1000
            problems.append(f"Dubash took {wait:.1f} s to answer")
    return problems


def judge(result: Result) -> list[str]:
    """Only words that were really heard count."""
    heard = [
        replace(turn, text=turn.heard_text, language=language_of(turn.heard_text))
        for turn in result.turns
        if turn.heard_text
    ]
    result = replace(result, turns=heard)
    kept = needs((not result.promise_lost, "Dubash promised a call and did not plan it"))
    return always(result) + right_price(result) + quick_enough(result) + kept


def saved_talk(db: sqlite3.Connection, conversation: str) -> Result:
    rows = db.execute(
        "SELECT * FROM turns WHERE conversation_id = ? ORDER BY start_ms, rowid", (conversation,)
    )
    turns = [
        Turn(
            speaker=row["speaker"],
            text=row["text"],
            heard_text=row["heard_text"],
            start_ms=row["start_ms"],
            end_ms=row["end_ms"],
            language=row["language"],
            interrupted=bool(row["interrupted"]),
        )
        for row in rows
    ]
    result = read_result(db, conversation, turns)
    planned = db.execute(
        "SELECT 1 FROM follow_ups WHERE task_id = ? AND contact_id = ?",
        (result.row["task_id"], result.row["contact_id"]),
    ).fetchone()
    confirmed = bool(result.confirmed_prices)
    lost = not planned and not confirmed and promised_time(db, conversation) is not None
    return replace(result, promise_lost=lost)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--last", type=int, default=NEEDED)
    last = parser.parse_args().last
    db = connect(get_settings().database_path)
    try:
        rows = db.execute(
            "SELECT id FROM conversations WHERE session_type = 'voice'"
            " AND recording_path IS NOT NULL ORDER BY started_at DESC, rowid DESC LIMIT ?",
            (last,),
        ).fetchall()
        in_a_row = 0
        for row in reversed(rows):
            problems = judge(saved_talk(db, row["id"]))
            in_a_row = 0 if problems else in_a_row + 1
            print(f"{row['id']}: {'failed' if problems else 'passed'}")
            for problem in problems:
                print(f"  {problem}")
        print(f"Passed in a row: {in_a_row}. Needed: {NEEDED}.")
    finally:
        db.close()
    return 0 if in_a_row >= NEEDED else 1


if __name__ == "__main__":
    sys.exit(main())
