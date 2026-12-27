"""Place one real phone call: `python -m dubash.phone_call --help`.

It calls a real person and costs real credits, so it shows everything first and asks for the last
four digits of the number. The server must be running, and Sarvam must be able to reach it.
"""

import argparse
import json
import logging
import sys
from datetime import date

from .clock import now, spoken_date, to_text
from .config import get_settings
from .credits import CreditGuard, NotConnected, SpendingRefused, phone_call_paise
from .db import connect, create_tables, new_id, transaction
from .desk.brief import LimitInText
from .desk.jobs import count_of
from .desk.offers import best_offers
from .memory import find_or_add_shop
from .money import format_rupees, rupees_to_paise
from .talk import report
from .voice_agents.real_call import CallRefused, RealCall, approve_call


def make_task(db, asked: argparse.Namespace) -> str:
    task, conversation = new_id("task"), new_id("conv")
    moment = to_text(now())
    with transaction(db):
        db.execute(
            "INSERT INTO tasks (id, state, user_name, user_language, item, quantity, needed_by,"
            " max_price_paise, shareable_facts, created_at, job)"
            " VALUES (?, 'Talking', ?, 'Hindi', ?, ?, ?, ?, ?, ?, ?)",
            (
                task,
                asked.user,
                asked.item,
                1 if asked.repair else asked.quantity,
                asked.needed_by.isoformat(),
                rupees_to_paise(asked.max_price),
                json.dumps(asked.fact),
                moment,
                "repair" if asked.repair else "buy",
            ),
        )
        contact = find_or_add_shop(db, asked.shop, asked.phone, asked.language)
        db.execute(
            "INSERT INTO conversations"
            " (id, task_id, contact_id, kind, session_type, state, started_at)"
            " VALUES (?, ?, ?, 'quote', 'voice', 'live', ?)",
            (conversation, task, contact, moment),
        )
    return conversation


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shop", required=True)
    parser.add_argument("--phone", required=True, help="+91 and ten digits")
    parser.add_argument("--item", required=True)
    parser.add_argument("--quantity", type=int, default=1)
    parser.add_argument("--needed-by", type=date.fromisoformat, required=True)
    parser.add_argument("--max-price", required=True, help="rupees for one. It stays secret")
    parser.add_argument("--user", required=True, help="the name that Dubash calls for")
    parser.add_argument("--fact", action="append", default=[], help="something it may tell")
    parser.add_argument("--language", choices=("Hindi", "English"), default="Hindi")
    parser.add_argument("--repair", action="store_true")
    asked = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(format="%(message)s")
    settings = get_settings()
    create_tables(settings.database_path)
    guard = CreditGuard(settings.database_path, settings)
    most = phone_call_paise(settings.max_conversation_seconds)
    what = asked.item if asked.repair else count_of(asked.quantity, asked.item)
    print(f"Dubash will CALL A REAL PERSON: {asked.shop}, {asked.phone}.")
    print(f"It asks about {what} by {spoken_date(asked.needed_by)}, for {asked.user}.")
    print(f"It only asks for a price. It buys nothing. Most it can cost: ₹{format_rupees(most)}.")
    if input("Type the last four digits of the number to call: ").strip() != asked.phone[-4:]:
        print("Nobody was called.")
        return 1
    db = connect(settings.database_path)
    try:
        conversation = make_task(db, asked)
        try:
            with transaction(db):
                approve_call(db, conversation, asked.phone)
            result = RealCall(settings, guard, conversation).run()
        except (
            CallRefused,
            LimitInText,
            NotConnected,
            SpendingRefused,
            ConnectionError,
        ) as problem:
            print(problem)
            return 1
        finally:
            db.execute(
                "UPDATE conversations SET state = 'interrupted' WHERE id = ? AND state = 'live'",
                (conversation,),
            )
            task = db.execute(
                "SELECT task_id FROM conversations WHERE id = ?", (conversation,)
            ).fetchone()[0]
            state = "AwaitingDealApproval" if best_offers(db, task) else "NoGoodOffer"
            db.execute("UPDATE tasks SET state = ? WHERE id = ?", (state, task))
        print(f"The call: {result.status}, {result.seconds or 0} seconds.")
        report(db, conversation)
        print(f"Estimated spending today: ₹{format_rupees(guard.spent_today_paise())}")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
