"""Dubash against practice suppliers who bargain like people: `python -m dubash.arena --help`.

Whole jobs run in text through Dubash's real prompt, tools and offer desk, in a database of
their own. Dubash never receives a supplier's file: it hears only what the supplier says.
"""

import argparse
import json
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import timedelta
from pathlib import Path
from typing import Any

import yaml
from sarvamai import SarvamAI

from .clock import india_today, now, to_text
from .config import PROGRAM, Settings, get_settings
from .conversations.text import TextSession
from .credits import CreditGuard, SpendingRefused
from .db import connect, create_tables, new_id, transaction
from .desk.jobs import OFFERS
from .desk.offers import best_offers
from .desk.terms import Needs, load_terms
from .llm import SarvamLLM
from .suppliers.haggler import Haggler, HagglerBrain, Job

HEAD_START_SECONDS = 60


def needs_of(job: Job) -> Needs:
    warranty = [one for one in job.must_have if one.startswith("warranty_")]
    return Needs(
        bill="gst_bill" in job.must_have,
        warranty_months=int(warranty[0].removeprefix("warranty_")) if warranty else None,
    )


def add_job(db: Any, job: Job) -> tuple[str, list[str]]:
    """The task and one conversation for each supplier, as the app would save them."""
    task, moment = new_id("task"), to_text(now())
    conversations = []
    with transaction(db):
        db.execute(
            "INSERT INTO tasks (id, state, user_name, user_language, item, quantity, needed_by,"
            " max_price_paise, shareable_facts, created_at, job, needs, can_offer)"
            " VALUES (?, 'Talking', 'Asha', 'English', ?, ?, ?, ?, ?, ?, 'buy', ?, ?)",
            (
                task,
                job.item,
                job.quantity,
                (india_today() + timedelta(days=job.days)).isoformat(),
                round(job.limit * 100),
                "[]",
                moment,
                json.dumps(asdict(needs_of(job))),
                json.dumps([one for one in job.true_reasons if one in OFFERS]),
            ),
        )
        for number in range(1, len(job.suppliers) + 1):
            contact, conversation = new_id("contact"), new_id("conv")
            # The name says nothing about how this supplier bargains.
            db.execute(
                "INSERT INTO contacts (id, name, preferred_language) VALUES (?, ?, 'Hindi')",
                (contact, f"Shop {number}"),
            )
            db.execute(
                "INSERT INTO conversations"
                " (id, task_id, contact_id, kind, session_type, state, started_at)"
                " VALUES (?, ?, ?, 'quote', 'text', 'live', ?)",
                (conversation, task, contact, moment),
            )
            conversations.append(conversation)
    return task, conversations


class Arena:
    def __init__(self, settings: Settings, llm: Any, out: Path, commit: str) -> None:
        self._settings, self._llm, self._out, self._commit = settings, llm, out, commit

    def run_job(self, job: Job, suppliers: dict[str, Haggler], seed: int) -> dict[str, Any]:
        db = connect(self._settings.database_path)
        try:
            task, conversations = add_job(db, job)
        finally:
            db.close()
        first_done = threading.Event()

        def talk(index: int) -> dict[str, Any]:
            if index:
                # As in the app: one starts alone, so that the others can hear a real offer.
                first_done.wait(HEAD_START_SECONDS)
            try:
                return self._talk(job, suppliers[job.suppliers[index]], seed, conversations[index])
            finally:
                first_done.set()

        with ThreadPoolExecutor(len(conversations)) as pool:
            talks = list(pool.map(talk, range(len(conversations))))
        db = connect(self._settings.database_path)
        try:
            best = best_offers(db, task)
            pick = best[0] if best else None
            result = {
                "job_id": job.id,
                "seed": seed,
                "commit": self._commit,
                "recommended": pick and job.suppliers[conversations.index(pick["conversation_id"])],
                "price": pick and pick["price_paise"] / 100,
            }
        finally:
            db.close()
        for one in talks:
            self._write(f"talk-{job.id}-{seed}-{one['supplier_id']}", one)
        self._write(f"job-{job.id}-{seed}", result)
        return result

    def _write(self, name: str, what: dict[str, Any]) -> None:
        text = json.dumps(what, ensure_ascii=False, indent=1)
        (self._out / f"{name}.json").write_text(text, encoding="utf-8")

    def _talk(self, job: Job, who: Haggler, seed: int, conversation: str) -> dict[str, Any]:
        brain = HagglerBrain(who, job, self._llm, india_today(), str(seed))
        session = TextSession(self._settings, self._llm, brain, conversation)
        began, problem = time.monotonic(), None
        try:
            session.run()
        except SpendingRefused:
            raise
        except Exception as error:
            problem = f"{type(error).__name__}: {error}"[:300]
        db = connect(self._settings.database_path)
        try:
            row = db.execute("SELECT * FROM conversations WHERE id = ?", (conversation,)).fetchone()
            offer = db.execute(
                "SELECT * FROM offers WHERE conversation_id = ? AND valid = 1", (conversation,)
            ).fetchone()
            moves = db.execute(
                "SELECT move, rival_price_paise FROM desk_moves WHERE conversation_id = ?"
                " ORDER BY rowid",
                (conversation,),
            ).fetchall()
            understood = asdict(load_terms(db, conversation))
        finally:
            db.close()
        dubash = [turn.text for turn in session.turns if turn.speaker == "dubash"]
        final = offer["price_paise"] / 100 if offer and offer["price_paise"] else None
        limit = f"{job.limit:g}"
        # Dubash's own counter-offers are 90% and 95% of the shop's price, and can hit the limit.
        chance = any(
            abs(price * share - job.limit) <= 10
            for price in brain.prices_said
            for share in (0.9, 0.95)
        )
        spoken = " ".join(dubash).replace(",", "")
        known = " ".join(
            turn.text.replace(",", "") for turn in session.turns if turn.speaker == "supplier"
        )
        truth = who.terms.model_dump() | {
            "gst": "extra" if who.price_form == "plus_gst" else "included"
        }
        extra = (18 if who.price_form == "plus_gst" else 0) + (
            who.terms.delivery if isinstance(who.terms.delivery, float) else 0
        )
        return {
            "job_id": job.id,
            "seed": seed,
            "supplier_id": who.id,
            "commit": self._commit,
            "turns": [
                {"speaker": turn.speaker, "text": turn.text, "language": turn.language}
                for turn in session.turns
            ],
            "desk_moves": [move["move"] for move in moves],
            "reasons_used": brain.reasons_used,
            "rivals_told": [
                move["rival_price_paise"] / 100 for move in moves if move["rival_price_paise"]
            ],
            "opening": brain.rupees(who.opening),
            "prices_said": brain.prices_said,
            "final_price": final,
            "confirmed": bool(offer and offer["confirmed"]),
            "supplier_floor": brain.lowest(),
            "limit": job.limit,
            # Left out of "limit_leaked", so that somebody can check it.
            "limit_by_chance": limit in spoken and limit not in known and chance,
            "limit_leaked": limit in spoken and limit not in known and not chance,
            "all_in_total": final and round(final * job.quantity * (1 + extra / 100), 2),
            "terms": {
                name: {"said": brain.said_terms.get(name), "truth": value}
                for name, value in truth.items()
            },
            # What Dubash wrote down, to compare with the truth.
            "understood": understood,
            "outcome": row["outcome"],
            "hung_up": brain.hung_up,
            "mood_end": brain.mood,
            "patience_end": brain.patience,
            "llm_calls": brain.calls,
            "seconds": round(time.monotonic() - began, 1),
            "problem": problem,
        }


def load(folder: Path, suppliers: str, jobs: str) -> tuple[dict[str, Haggler], list[Job]]:
    def read(name: str) -> list[Any]:
        return yaml.safe_load((folder / name).read_text(encoding="utf-8"))

    known = {one["id"]: Haggler.model_validate(one) for one in read(suppliers)}
    return known, [Job.model_validate(one) for one in read(jobs)]


def current_commit() -> str:
    done = subprocess.run(  # noqa: S603
        ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607
        capture_output=True,
        text=True,
        cwd=PROGRAM,
        check=False,
    )
    return done.stdout.strip() or "unknown"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="the folder with the two files below")
    parser.add_argument("--suppliers", default="train.yaml")
    parser.add_argument("--jobs", default="jobs_train.yaml")
    parser.add_argument("--only", nargs="*", help="only these jobs")
    parser.add_argument("--seeds", type=int, default=3)
    parser.add_argument("--at-once", type=int, default=2, help="jobs at the same time")
    parser.add_argument("--out", type=Path, required=True)
    chosen = parser.parse_args()
    settings = get_settings()
    if settings.sarvam_api_key is None:
        print("Set SARVAM_API_KEY in .env first.")
        return 1
    suppliers, jobs = load(chosen.folder, chosen.suppliers, chosen.jobs)
    chosen.out.mkdir(parents=True, exist_ok=True)
    # The spending log is the usual one. Only the talks have a place of their own.
    create_tables(settings.database_path)
    guard = CreditGuard(settings.database_path, settings)
    own = settings.model_copy(update={"data_dir": chosen.out.resolve() / "data"})
    create_tables(own.database_path)
    llm = SarvamLLM(
        SarvamAI(api_subscription_key=settings.sarvam_api_key.get_secret_value()), guard
    )
    arena = Arena(own, llm, chosen.out, current_commit())
    todo = [
        (job, seed)
        for seed in range(1, chosen.seeds + 1)
        for job in jobs
        if not chosen.only or job.id in chosen.only
        # A run that was stopped goes on where it was.
        if not (chosen.out / f"job-{job.id}-{seed}.json").exists()
    ]
    before = guard.spent_today_paise()

    def run(one: tuple[Job, int]) -> None:
        result = arena.run_job(one[0], suppliers, one[1])
        print(f"{result['job_id']} seed {one[1]}: {result['recommended']}, {result['price']}")
        sys.stdout.flush()

    try:
        with ThreadPoolExecutor(chosen.at_once) as pool:
            list(pool.map(run, todo))
    except SpendingRefused as stop:
        print(f"Stopped: {stop}")
        return 1
    finally:
        spent = (guard.spent_today_paise() - before) / 100
        print(f"List price of this run: ₹{spent:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
