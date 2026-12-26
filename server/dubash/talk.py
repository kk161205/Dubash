"""Hold one short paid conversation with a dummy supplier: `python -m dubash.talk`."""

import argparse
import asyncio
import json
import sys
from datetime import date, timedelta

from sarvamai import SarvamAI

from .clock import india_today, now, to_text
from .config import get_settings
from .credits import CreditGuard, NotConnected, SpendingRefused
from .db import connect, create_tables, new_id, transaction
from .llm import SarvamLLM
from .money import format_rupees
from .speech import SarvamSpeech
from .suppliers.brain import SupplierBrain
from .suppliers.cards import RoleCard, load_card
from .voice_agents.session import VoiceNotSetUp, VoiceSession


def make_example(db, card: RoleCard, today: date, session_type: str = "voice") -> str:
    """The demo task: 50 chairs within a week, at most ₹700 each, or the repair of a fan."""
    repair = card.work == "repair"
    item, quantity, facts = "chairs", 50, []
    if repair:
        item, quantity = "the repair of a ceiling fan", 1
        facts = ["It makes a loud noise and turns slowly", "It is in a flat in Jaipur"]
    task, contact, conversation = new_id("task"), new_id("contact"), new_id("conv")
    moment = to_text(now())
    with transaction(db):
        db.execute(
            "INSERT INTO tasks (id, state, user_name, user_language, item, quantity, needed_by,"
            " max_price_paise, shareable_facts, created_at, job)"
            " VALUES (?, 'Talking', 'Asha', 'Hindi', ?, ?, ?, 70000, ?, ?, ?)",
            (
                task,
                item,
                quantity,
                (today + timedelta(days=7)).isoformat(),
                json.dumps(facts),
                moment,
                "repair" if repair else "buy",
            ),
        )
        db.execute(
            "INSERT INTO contacts (id, name, preferred_language) VALUES (?, ?, ?)",
            (contact, card.display_name, card.languages.start),
        )
        db.execute(
            "INSERT INTO conversations"
            " (id, task_id, contact_id, kind, session_type, state, started_at)"
            " VALUES (?, ?, ?, 'quote', ?, 'live', ?)",
            (conversation, task, contact, session_type, moment),
        )
    return conversation


def report(db, conversation: str) -> None:
    rows = db.execute(
        "SELECT * FROM turns WHERE conversation_id = ? ORDER BY start_ms, rowid", (conversation,)
    )
    for row in rows:
        cut = " [cut off]" if row["interrupted"] else ""
        at = "" if row["start_ms"] is None else f"{row['start_ms'] / 1000:6.1f}s  "
        print(f"{at}{row['speaker']}: {row['heard_text']}{cut}")
    for row in db.execute("SELECT * FROM offers WHERE conversation_id = ?", (conversation,)):
        price = format_rupees(row["price_paise"]) if row["price_paise"] else "unclear"
        print(f"Offer: {price} rupees, confirmed: {bool(row['confirmed'])}")
    row = db.execute(
        "SELECT state, outcome, recording_path FROM conversations WHERE id = ?", (conversation,)
    ).fetchone()
    print(f"State: {row['state']}. Outcome: {row['outcome']}. Recording: {row['recording_path']}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--supplier", default="supplier_1")
    parser.add_argument("--phone", action="store_true", help="phone sound with shop noise")
    chosen = parser.parse_args()
    card = load_card(chosen.supplier)
    settings = get_settings()
    if settings.sarvam_api_key is None:
        print("Set SARVAM_API_KEY in .env first.")
        return 1
    create_tables(settings.database_path)
    guard = CreditGuard(settings.database_path, settings)
    client = SarvamAI(api_subscription_key=settings.sarvam_api_key.get_secret_value())
    today = india_today()
    db = connect(settings.database_path)
    try:
        conversation = make_example(db, card, today)
        session = VoiceSession(
            settings,
            guard,
            SarvamSpeech(client, guard),
            SupplierBrain(card, SarvamLLM(client, guard), today, conversation),
            card.voice.speaker,
            conversation,
            phone=chosen.phone,
        )
        try:
            asyncio.run(session.run())
        except (SpendingRefused, VoiceNotSetUp, NotConnected, ConnectionError) as problem:
            print(problem)
            return 1
        finally:
            report(db, conversation)
            print(f"Estimated spending today: ₹{format_rupees(guard.spent_today_paise())}")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
