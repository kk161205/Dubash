"""The second approval. It covers exact terms and works once."""

import hashlib
import json
import sqlite3
from datetime import date

from ..clock import hours_later, now, to_text
from ..db import new_id
from .offers import best_offers

APPROVAL_HOURS = 24


class ApprovalRefused(Exception):
    pass


def fingerprint(
    contact_id: str, item: str, price_paise: int, quantity: int, delivery_date: str
) -> str:
    terms = json.dumps([contact_id, item, price_paise, quantity, delivery_date])
    return hashlib.sha256(terms.encode()).hexdigest()


def approve_offer(db: sqlite3.Connection, task_id: str, offer_id: str) -> str:
    """Record the user's yes to one offer. An earlier unused yes for the task ends."""
    task = db.execute("SELECT state, item FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if task is None or task["state"] != "AwaitingDealApproval":
        raise ApprovalRefused("This task is not waiting for a deal to be approved.")
    offer = next((row for row in best_offers(db, task_id) if row["id"] == offer_id), None)
    if offer is None:
        raise ApprovalRefused("This offer is no longer open, or it does not meet the task.")
    moment = now()
    db.execute(
        "UPDATE approvals SET cancelled_at = ?"
        " WHERE task_id = ? AND used_at IS NULL AND cancelled_at IS NULL",
        (to_text(moment), task_id),
    )
    approval_id = new_id("approval")
    db.execute(
        "INSERT INTO approvals (id, task_id, offer_id, terms_fingerprint, created_at, expires_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (
            approval_id,
            task_id,
            offer_id,
            fingerprint(
                offer["contact_id"],
                task["item"],
                offer["price_paise"],
                offer["quantity"],
                offer["delivery_date"],
            ),
            to_text(moment),
            to_text(hours_later(moment, APPROVAL_HOURS)),
        ),
    )
    return approval_id


def cancel_approvals(db: sqlite3.Connection, task_id: str) -> None:
    """The user changed their mind. This also stops a confirmation in progress."""
    db.execute(
        "UPDATE approvals SET cancelled_at = ?"
        " WHERE task_id = ? AND result IS NULL AND cancelled_at IS NULL",
        (to_text(now()), task_id),
    )


def start_confirming(db: sqlite3.Connection, approval_id: str, session_type: str) -> str:
    """Use the approval, and open the one confirming conversation it allows."""
    moment = to_text(now())
    used = db.execute(
        "UPDATE approvals SET used_at = ? WHERE id = ? AND used_at IS NULL"
        " AND cancelled_at IS NULL AND expires_at > ?",
        (moment, approval_id, moment),
    )
    if used.rowcount != 1:
        raise ApprovalRefused("This approval was already used, was cancelled or has ended.")
    row = db.execute(
        "SELECT approvals.task_id, conversations.contact_id FROM approvals"
        " JOIN offers ON offers.id = approvals.offer_id"
        " JOIN conversations ON conversations.id = offers.conversation_id"
        " WHERE approvals.id = ?",
        (approval_id,),
    ).fetchone()
    conversation_id = new_id("conv")
    db.execute(
        "INSERT INTO conversations"
        " (id, task_id, contact_id, kind, session_type, state, approval_id, started_at)"
        " VALUES (?, ?, ?, 'confirm', ?, 'live', ?, ?)",
        (conversation_id, row["task_id"], row["contact_id"], session_type, approval_id, moment),
    )
    db.execute("UPDATE tasks SET state = 'Confirming' WHERE id = ?", (row["task_id"],))
    return conversation_id


def check_open(db: sqlite3.Connection, conversation: sqlite3.Row) -> sqlite3.Row:
    """The approval behind this conversation, unless it can no longer be used."""
    approval = db.execute(
        "SELECT * FROM approvals WHERE id = ?", (conversation["approval_id"],)
    ).fetchone()
    if conversation["kind"] != "confirm" or approval is None:
        raise ApprovalRefused("There is no approval for this conversation.")
    if not approval["result"] and (
        approval["cancelled_at"] or approval["expires_at"] <= to_text(now())
    ):
        raise ApprovalRefused("The approval was cancelled or has ended.")
    return approval


def confirm_terms(
    db: sqlite3.Connection,
    conversation: sqlite3.Row,
    price_paise: int | None,
    quantity: int | None,
    delivery_date: date | None,
) -> str:
    """MATCH only if every term is exactly what the user approved.

    The first answer stands. After CHANGED, only a new approval can lead to a deal.
    """
    approval = check_open(db, conversation)
    if approval["result"]:
        return approval["result"]
    task = db.execute(
        "SELECT id, item FROM tasks WHERE id = ?", (conversation["task_id"],)
    ).fetchone()
    matches = (
        price_paise is not None
        and quantity is not None
        and delivery_date is not None
        and fingerprint(
            conversation["contact_id"],
            task["item"],
            price_paise,
            quantity,
            delivery_date.isoformat(),
        )
        == approval["terms_fingerprint"]
    )
    result = "MATCH" if matches else "CHANGED"
    db.execute("UPDATE approvals SET result = ? WHERE id = ?", (result, approval["id"]))
    if not matches:
        # The supplier no longer stands by these terms, so nobody may rely on them.
        db.execute("UPDATE offers SET valid = 0 WHERE id = ?", (approval["offer_id"],))
    db.execute(
        "UPDATE tasks SET state = ? WHERE id = ?",
        ("Agreed" if matches else "AwaitingDealApproval", task["id"]),
    )
    return result
