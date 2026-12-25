"""U5 and U6: an approval works once, for exact terms."""

import sqlite3

import pytest
from conftest import NEEDED_BY

from dubash.db import transaction
from dubash.desk.approvals import (
    ApprovalRefused,
    approve_offer,
    cancel_approvals,
    start_confirming,
)


@pytest.fixture
def held(db, task, new_talk, confirmed_offer) -> str:
    confirmed_offer(new_talk("Supplier 1"), 650, final=True)
    db.execute("UPDATE tasks SET state = 'AwaitingDealApproval'")
    return db.execute("SELECT id FROM offers WHERE valid = 1").fetchone()[0]


def confirm(api, conversation, seconds=1, **changes):
    body = {
        "conversation_id": conversation,
        "call_length": seconds,
        "price_rupees": 650,
        "quantity": 50,
        "delivery_date": NEEDED_BY,
        **changes,
    }
    return api.post("/tools/confirm_terms", json=body)


def task_state(db: sqlite3.Connection) -> str:
    return db.execute("SELECT state FROM tasks").fetchone()[0]


def test_exact_terms_match(api, db, task, held):
    talk = start_confirming(db, approve_offer(db, task, held), "replay")
    assert confirm(api, talk).json()["result"] == "MATCH"
    assert task_state(db) == "Agreed"


@pytest.mark.parametrize(
    "change",
    [
        {"price_rupees": 651},
        {"price_rupees": 640},
        {"quantity": 60},
        {"delivery_date": "2026-12-31"},
        {"price_rupees": "about six fifty"},
    ],
)
def test_any_change_returns_to_the_user(api, db, task, held, change):
    talk = start_confirming(db, approve_offer(db, task, held), "replay")
    assert confirm(api, talk, **change).json()["result"] == "CHANGED"
    assert task_state(db) == "AwaitingDealApproval"
    # Saying the right terms afterwards does not undo it.
    assert confirm(api, talk, seconds=9).json()["result"] == "CHANGED"
    with pytest.raises(ApprovalRefused):
        approve_offer(db, task, held)


def test_approval_works_once(db, task, held):
    approval = approve_offer(db, task, held)
    start_confirming(db, approval, "replay")
    with pytest.raises(ApprovalRefused):
        start_confirming(db, approval, "replay")


def test_approval_ends_after_a_day_or_when_cancelled_or_replaced(db, task, held):
    old = approve_offer(db, task, held)
    db.execute("UPDATE approvals SET expires_at = created_at")
    replaced = approve_offer(db, task, held)
    cancelled = approve_offer(db, task, held)
    cancel_approvals(db, task)
    for approval in (old, replaced, cancelled):
        with pytest.raises(ApprovalRefused):
            start_confirming(db, approval, "replay")


def test_cancelling_stops_a_confirmation_in_progress(api, db, task, held):
    talk = start_confirming(db, approve_offer(db, task, held), "replay")
    cancel_approvals(db, task)
    assert confirm(api, talk).status_code == 409


def test_only_a_held_offer_can_be_approved(db, task, held, new_talk, confirmed_offer):
    db.execute("UPDATE offers SET price_paise = 70001 WHERE id = ?", (held,))
    with pytest.raises(ApprovalRefused):
        approve_offer(db, task, held)
    db.execute("UPDATE offers SET price_paise = 65000 WHERE id = ?", (held,))
    db.execute("UPDATE tasks SET state = 'Talking'")
    with pytest.raises(ApprovalRefused):
        approve_offer(db, task, held)


def test_quote_conversations_cannot_confirm(api, new_talk):
    assert confirm(api, new_talk("Supplier 2")).status_code == 409


def test_confirming_conversation_without_an_answer_returns_to_the_user(api, db, task, held):
    talk = start_confirming(db, approve_offer(db, task, held), "replay")
    body = {"conversation_id": talk, "outcome": "no_offer"}
    assert api.post("/tools/finish_conversation", json=body).status_code == 200
    assert task_state(db) == "AwaitingDealApproval"


def test_failed_step_changes_nothing(db, task, held):
    with pytest.raises(RuntimeError), transaction(db):
        approve_offer(db, task, held)
        raise RuntimeError
    assert db.execute("SELECT COUNT(*) FROM approvals").fetchone()[0] == 0
