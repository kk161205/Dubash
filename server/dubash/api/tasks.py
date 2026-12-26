"""Endpoints for the web app."""

import json
import secrets
import sqlite3
from datetime import date, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import documents
from ..clock import india_today, now, to_text
from ..conversations.manager import MAX_AT_ONCE, ConversationManager, NotPossible
from ..credits import SpendingRefused
from ..db import new_id, transaction
from ..desk.approvals import ApprovalRefused
from ..desk.jobs import Kind
from ..desk.offers import best_offers, is_real, prices_given, rivals_told
from ..documents import DocumentProblem
from ..finder.suppliers import MOST_SUPPLIERS, find_suppliers
from ..finder.web import SearchFailed
from ..languages import LANGUAGES, UserLanguage
from ..memory import find_or_add
from ..money import rupees_to_paise
from ..planner.files import MAX_BYTES, FileProblem, read_suppliers
from ..planner.plan import PlanFailed, TaskCard, make_plan, mentions_price
from ..reporter.report import closest_offer
from ..speech import MAX_LISTEN_SECONDS
from ..suppliers.person import PERSON, ROUNDS, Round
from .deps import Config, Database, local_only, manager, share_of

router = APIRouter(prefix="/api", dependencies=[Depends(local_only)])

# A little sound before and after the words, so that they do not start or end sharply.
PROOF_MARGIN_MS = 300
# Who plays the people that Dubash talks to.
CARDS: dict[str, str] = {"buy": "supplier", "repair": "repair"}
MAX_AUDIO_BYTES = 5 * 1024 * 1024


Manager = Annotated[ConversationManager, Depends(manager)]


def sarvam(request: Request) -> Any:
    """The model and speech wrappers, if a key is set."""
    if request.app.state.llm is None:
        raise HTTPException(409, "Set SARVAM_API_KEY in .env, then restart the server.")
    return request.app.state


Sarvam = Annotated[Any, Depends(sarvam)]


class Words(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class Supplier(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    language: Literal["Hindi", "English"] | None = None


class Shop(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    phone: str = Field(pattern=r"^\+91[1-9]\d{9}$")
    area: str | None = Field(default=None, max_length=120)
    source: str = Field(pattern=r"^https?://", max_length=2000)


class NewTask(BaseModel):
    user_name: str = Field(min_length=1, max_length=80)
    user_language: UserLanguage
    job: Kind = "buy"
    item: str = Field(min_length=1, max_length=100)
    quantity: int = Field(gt=0, le=1_000_000)
    needed_by: date
    max_price_rupees: str
    shareable_facts: list[Annotated[str, Field(max_length=200)]] = Field(default=[], max_length=10)
    # Played by an AI. Without them, the task is only for real shops.
    suppliers: list[Supplier] = Field(default=[], max_length=MAX_AT_ONCE)
    shops: list[Shop] = Field(default=[], max_length=MOST_SUPPLIERS)


class Start(BaseModel):
    session_type: Literal["text", "voice"] = "text"


def found(row: sqlite3.Row | None) -> sqlite3.Row:
    if row is None:
        raise HTTPException(404, "Not found.")
    return row


@router.post("/speech", dependencies=[share_of("speech")])
def listen(
    state: Sarvam, audio: Annotated[UploadFile, File()], seconds: Annotated[float, Form()]
) -> dict[str, str | None]:
    if not 0 < seconds <= MAX_LISTEN_SECONDS:
        raise HTTPException(422, f"Speak for at most {MAX_LISTEN_SECONDS} seconds.")
    sound = audio.file.read(MAX_AUDIO_BYTES + 1)
    if len(sound) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "The recording is too large.")
    try:
        heard = state.speech.listen(sound, audio.filename or "task.webm", seconds)
    except SpendingRefused as refused:
        raise HTTPException(402, str(refused)) from None
    return {"text": heard.text, "language_code": heard.language_code}


@router.post("/files")
def read_file(file: Annotated[UploadFile, File()]) -> dict[str, Any]:
    try:
        rows = read_suppliers(file.filename or "", file.file.read(MAX_BYTES + 1))
    except FileProblem as problem:
        raise HTTPException(422, str(problem)) from None
    return {
        "suppliers": [{"name": row.name, "language": row.language} for row in rows[:MAX_AT_ONCE]],
        "left_out": max(0, len(rows) - MAX_AT_ONCE),
    }


@router.post("/plan", dependencies=[share_of("plan")])
def plan(words: Words, state: Sarvam) -> TaskCard:
    try:
        return make_plan(state.llm, words.text, india_today())
    except SpendingRefused as refused:
        raise HTTPException(402, str(refused)) from None
    except PlanFailed as failed:
        raise HTTPException(422, str(failed)) from None


class Wanted(BaseModel):
    job: Kind = "buy"
    item: str = Field(min_length=2, max_length=100)
    place: str = Field(min_length=2, max_length=80)


@router.post("/suppliers", dependencies=[share_of("find")])
def find(wanted: Wanted, state: Sarvam) -> list[dict[str, str | None]]:
    """Real suppliers from the web, each with the page where its number is printed."""
    try:
        found = find_suppliers(
            state.search, state.llm, wanted.item, wanted.place, repair=wanted.job == "repair"
        )
    except SpendingRefused as refused:
        raise HTTPException(402, str(refused)) from None
    except SearchFailed as failed:
        raise HTTPException(502, str(failed)) from None
    return [one.as_json() for one in found]


@router.post("/document", dependencies=[share_of("document")])
def read_document(state: Sarvam, file: Annotated[UploadFile, File()]) -> TaskCard:
    """A photo or PDF of a bill or quote becomes a plan to get the same thing for less.

    The paper is read once and not kept.
    """
    try:
        words = state.documents.read(file.file.read(documents.MAX_BYTES + 1))
        return make_plan(state.llm, words, india_today(), paper=True)
    except SpendingRefused as refused:
        raise HTTPException(402, str(refused)) from None
    except (DocumentProblem, PlanFailed) as problem:
        raise HTTPException(422, str(problem)) from None


@router.post("/tasks")
def create_task(task: NewTask, db: Database) -> dict[str, str]:
    if not (task.suppliers or task.shops):
        raise HTTPException(422, "Add at least one supplier.")
    limit = rupees_to_paise(task.max_price_rupees)
    if limit is None:
        raise HTTPException(422, "The highest price is not a clear amount.")
    shared = [task.item, task.user_name, *task.shareable_facts]
    shared += [supplier.name for supplier in (*task.suppliers, *task.shops)]
    if any(mentions_price(text, limit) for text in shared):
        raise HTTPException(422, "Suppliers would hear your highest price. Remove it.")
    names = {supplier.name.strip().lower() for supplier in task.suppliers}
    if len(names) != len(task.suppliers) or "" in names:
        raise HTTPException(422, "Each supplier needs a different name.")
    task_id = new_id("task")
    with transaction(db):
        db.execute(
            "INSERT INTO tasks (id, state, user_name, user_language, item, quantity, needed_by,"
            " max_price_paise, shareable_facts, created_at, job)"
            " VALUES (?, 'AwaitingPlanApproval', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                task_id,
                task.user_name,
                task.user_language,
                task.item,
                1 if task.job == "repair" else task.quantity,
                task.needed_by.isoformat(),
                limit,
                json.dumps(task.shareable_facts),
                to_text(now()),
                task.job,
            ),
        )
        for position, supplier in enumerate(task.suppliers, start=1):
            contact = find_or_add(db, supplier.name.strip(), supplier.language)
            db.execute(
                "INSERT INTO task_contacts VALUES (?, ?, ?, ?)",
                (task_id, contact, position, f"{CARDS[task.job]}_{position}"),
            )
        db.executemany(
            "INSERT INTO shops VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (new_id("shop"), task_id, position, one.name, one.phone, one.area, one.source)
                for position, one in enumerate(task.shops, start=1)
            ],
        )
    return {"id": task_id}


class CallShop(BaseModel):
    # Typed by the user for each call, so that a wrong click calls nobody.
    last_four: str = Field(max_length=10)


@router.post("/shops/{shop_id}/call")
def call_shop(shop_id: str, asked: CallShop, manager: Manager) -> dict[str, str]:
    """One phone call to one real person. The user approves each call by itself."""
    try:
        return {"conversation_id": manager.call_shop(shop_id, asked.last_four.strip())}
    except NotPossible as problem:
        raise HTTPException(409, str(problem)) from None


@router.post("/game", dependencies=[share_of("game")])
def play(db: Database, manager: Manager) -> dict[str, str]:
    """The visitor is the shopkeeper, and Dubash calls them for an invented buyer."""
    chosen = secrets.choice(ROUNDS)
    task_id = new_id("task")
    with transaction(db):
        db.execute(
            "INSERT INTO tasks (id, state, user_name, user_language, item, quantity, needed_by,"
            " max_price_paise, shareable_facts, created_at)"
            " VALUES (?, 'AwaitingPlanApproval', 'Asha', 'English', ?, ?, ?, ?, '[]', ?)",
            (
                task_id,
                chosen.item,
                chosen.quantity,
                (india_today() + timedelta(days=7)).isoformat(),
                chosen.limit_paise,
                to_text(now()),
            ),
        )
        contact = find_or_add(db, "Your shop", None)
        db.execute("INSERT INTO task_contacts VALUES (?, ?, 1, ?)", (task_id, contact, PERSON))
    try:
        manager.start_quotes(task_id, "text")
    except NotPossible as problem:
        raise HTTPException(409, str(problem)) from None
    return {"id": task_id}


class Answer(BaseModel):
    text: str = Field(min_length=1, max_length=300)


@router.post("/conversations/{conversation_id}/say")
def say(conversation_id: str, answer: Answer, manager: Manager) -> dict[str, bool]:
    try:
        manager.answer(conversation_id, answer.text)
    except NotPossible as problem:
        raise HTTPException(409, str(problem)) from None
    return {"ok": True}


def game_of(db: sqlite3.Connection, task: sqlite3.Row) -> Round | None:
    """What the player may see. The buyer's limit stays hidden while they talk."""
    played = db.execute(
        "SELECT 1 FROM task_contacts WHERE task_id = ? AND card_id = ?", (task["id"], PERSON)
    ).fetchone()
    return next((one for one in ROUNDS if played and one.item == task["item"]), None)


@router.post("/tasks/{task_id}/approve-plan", dependencies=[share_of("talk")])
def approve_plan(task_id: str, start: Start, manager: Manager) -> dict[str, bool]:
    try:
        manager.start_quotes(task_id, start.session_type)
    except NotPossible as problem:
        raise HTTPException(409, str(problem)) from None
    return {"ok": True}


@router.post("/offers/{offer_id}/approve", dependencies=[share_of("deal")])
def approve(offer_id: str, manager: Manager) -> dict[str, str]:
    try:
        return {"conversation_id": manager.confirm_offer(offer_id)}
    except (NotPossible, ApprovalRefused) as problem:
        raise HTTPException(409, str(problem)) from None


@router.post("/tasks/{task_id}/cancel")
def cancel(task_id: str, manager: Manager) -> dict[str, bool]:
    try:
        manager.cancel(task_id)
    except NotPossible as problem:
        raise HTTPException(409, str(problem)) from None
    return {"ok": True}


@router.get("/tasks/{task_id}")
def show_task(task_id: str, db: Database, manager: Manager) -> dict[str, Any]:
    task = found(db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone())
    good = [row["id"] for row in best_offers(db, task_id)]
    closest = None if good else closest_offer(db, task_id)
    conversations = []
    for row in db.execute(
        "SELECT conversations.*, contacts.name, contacts.best_time FROM conversations"
        " JOIN contacts ON contacts.id = conversations.contact_id WHERE task_id = ?"
        " ORDER BY conversations.started_at, conversations.rowid",
        (task_id,),
    ).fetchall():
        conversations.append(show_conversation(db, manager, row))
    follow_ups = db.execute(
        "SELECT contacts.name AS supplier, due_at, state FROM follow_ups"
        " JOIN contacts ON contacts.id = follow_ups.contact_id"
        " WHERE task_id = ? AND state IN ('waiting', 'missed') ORDER BY due_at",
        (task_id,),
    ).fetchall()
    report = db.execute(
        "SELECT text, language FROM reports WHERE task_id = ?", (task_id,)
    ).fetchone()
    game = game_of(db, task)
    playing = game is not None and task["state"] == "Talking"
    return {
        "id": task_id,
        "game": {"cost_paise": game.cost_paise} if game else None,
        "state": task["state"],
        "job": task["job"],
        "item": task["item"],
        "quantity": task["quantity"],
        "needed_by": task["needed_by"],
        "max_price_paise": None if playing else task["max_price_paise"],
        "user_language": task["user_language"],
        "conversations": conversations,
        "follow_ups": [dict(row) for row in follow_ups],
        "shops": [
            dict(row)
            for row in db.execute(
                "SELECT id, name, phone, area, source FROM shops WHERE task_id = ?"
                " ORDER BY position",
                (task_id,),
            )
        ],
        "real": is_real(db, task_id),
        "good_offers": good,
        "closest_offer": closest["id"] if closest else None,
        "report": report["text"] if report else None,
        "report_language": LANGUAGES[report["language"]].code if report else None,
    }


def proof_of(
    db: sqlite3.Connection, conversation_id: str, price_paise: int
) -> dict[str, Any] | None:
    """The moment in the recording when the supplier last said this price itself."""
    for turn in db.execute(
        "SELECT heard_text, start_ms, end_ms FROM turns WHERE conversation_id = ?"
        " AND speaker = 'supplier' AND start_ms IS NOT NULL ORDER BY start_ms DESC",
        (conversation_id,),
    ):
        if price_paise in prices_given(turn["heard_text"] or ""):
            return {
                "words": turn["heard_text"],
                "from_seconds": max(0, turn["start_ms"] - PROOF_MARGIN_MS) / 1000,
                "to_seconds": (turn["end_ms"] + PROOF_MARGIN_MS) / 1000,
            }
    return None


def show_conversation(
    db: sqlite3.Connection, manager: ConversationManager, row: sqlite3.Row
) -> dict[str, Any]:
    turns = manager.turns_now(row["id"])
    if turns is None:
        said = [
            dict(turn)
            for turn in db.execute(
                "SELECT speaker, language, heard_text, interrupted FROM turns"
                " WHERE conversation_id = ? ORDER BY start_ms, rowid",
                (row["id"],),
            )
        ]
    elif row["outcome"] == "recording_refused":
        said = []
    else:
        said = [
            {
                "speaker": turn.speaker,
                "language": turn.language,
                "heard_text": turn.heard_text,
                "interrupted": turn.interrupted,
            }
            for turn in turns
        ]
    offer = db.execute(
        "SELECT id, price_paise, quantity, delivery_date, confirmed, final, original_words"
        " FROM offers WHERE conversation_id = ? AND valid = 1",
        (row["id"],),
    ).fetchone()
    proof = None
    if offer and offer["confirmed"] and row["recording_path"]:
        proof = proof_of(db, row["id"], offer["price_paise"])
    moves = db.execute(
        "SELECT move, rival_price_paise FROM desk_moves WHERE conversation_id = ?"
        " ORDER BY created_at",
        (row["id"],),
    ).fetchall()
    wants_person = db.execute(
        "SELECT reason FROM human_requests WHERE conversation_id = ?", (row["id"],)
    ).fetchone()
    return {
        "id": row["id"],
        "supplier": row["name"],
        "kind": row["kind"],
        "state": row["state"],
        "outcome": row["outcome"],
        "best_time": row["best_time"] if row["outcome"] == "busy" else None,
        "wants_person": wants_person["reason"] if wants_person else None,
        "has_recording": row["recording_path"] is not None,
        "proof": proof,
        "waits_for_you": manager.waits_for_person(row["id"]),
        "problem": manager.problems.get(row["id"]),
        "turns": said,
        "offer": dict(offer) if offer else None,
        "moves": [dict(move) for move in moves],
        "rivals_told": rivals_told(
            [move["rival_price_paise"] for move in moves if move["rival_price_paise"]],
            [turn["heard_text"] or "" for turn in said if turn["speaker"] == "dubash"],
        ),
    }


@router.get("/conversations/{conversation_id}/recording")
def recording(conversation_id: str, db: Database, config: Config) -> FileResponse:
    row = found(
        db.execute(
            "SELECT recording_path FROM conversations WHERE id = ? AND recording_path IS NOT NULL",
            (conversation_id,),
        ).fetchone()
    )
    path = config.data_path / row["recording_path"]
    if not path.is_file():
        raise HTTPException(404, "Not found.")
    return FileResponse(path, media_type="audio/wav")


@router.post("/tasks/{task_id}/speak", dependencies=[share_of("report")])
def speak_report(task_id: str, db: Database, config: Config, state: Sarvam) -> Response:
    """Read the report aloud with Bulbul. The sound is kept, so repeats are free."""
    row = found(db.execute("SELECT * FROM reports WHERE task_id = ?", (task_id,)).fetchone())
    kept = config.data_path / "reports" / f"{task_id}.wav"
    if not kept.exists():
        try:
            sound = state.speech.speak(
                row["text"],
                language_code=LANGUAGES[row["language"]].code,
                speaker=LANGUAGES[row["language"]].voice,
            )
        except SpendingRefused as refused:
            raise HTTPException(402, str(refused)) from None
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_bytes(sound)
    return Response(kept.read_bytes(), media_type="audio/wav")
