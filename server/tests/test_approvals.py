"""U5 and U6: an approval works once, for exact terms."""

import sqlite3
from datetime import date

import pytest
from conftest import NEEDED_BY

from dubash.conversations.guards import says_confirmed
from dubash.db import transaction
from dubash.desk.approvals import (
    ApprovalRefused,
    approve_offer,
    cancel_approvals,
    start_confirming,
)
from dubash.desk.confirming import Approved, agrees_to_all, read_out, says_whole_order
from dubash.desk.jobs import job_for
from dubash.desk.terms import Terms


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
    first = confirm(api, talk).json()
    assert first["status"] == "READ_OUT" and task_state(db) == "Confirming"
    assert confirm(api, talk, seconds=2).json()["status"] == "READ_OUT"  # Nobody could answer yet.
    assert confirm(api, talk, seconds=9).json()["result"] == "MATCH"
    assert task_state(db) == "Agreed"


READ_IT = "To confirm: 650 rupees each, all 50 pieces, by 1 January. Is that right?"


@pytest.mark.parametrize(
    ("answer", "result"),
    [
        ("Yes, that is right.", "MATCH"),
        ("हाँ जी, सही है।", "MATCH"),
        ("Yes, 650 rupees, 50 pieces by 1 January.", "MATCH"),
        ("Yes, right, GST is included.", "MATCH"),
        ("जी हाँ, दो मिनट हैं। बताइए, क्या चाहिए?", None),
        ("Hello? Who is this?", None),
        ("Yes, but GST is extra.", "CHANGED"),
        ("Yes, right, delivery is extra.", "CHANGED"),
        ("Yes, but only 30 pieces.", None),
        ("Yes, right, by 5 January.", None),
        ("No, that is wrong.", None),
        ("Yes, but it is 690 rupees now.", "CHANGED"),
    ],
)
def test_only_a_yes_to_the_whole_order_confirms_it(api, db, task, held, answer, result):
    talk = start_confirming(db, approve_offer(db, task, held), "text")
    turns = [["dubash", "Hello"], ["supplier", "Yes?"], ["dubash", READ_IT], ["supplier", answer]]
    assert confirm(api, talk, turns=turns).json().get("result") == result
    states = {"MATCH": "Agreed", "CHANGED": "AwaitingDealApproval", None: "Confirming"}
    assert task_state(db) == states[result]


@pytest.mark.parametrize(
    "said",
    [
        "Asha has approved your offer.",
        "650 rupees each, by 1 January. Is that right?",
        "650 rupees each for 50 pieces. Is that right?",
        "50 pieces by 1 January. Is that right?",
    ],
)
def test_a_yes_to_less_than_the_whole_order_confirms_nothing(api, db, task, held, said):
    talk = start_confirming(db, approve_offer(db, task, held), "text")
    turns = [["dubash", said], ["supplier", "जी हाँ, सही है।"]]
    first = confirm(api, talk, turns=turns).json()
    assert first["status"] == "READ_OUT" and "result" not in first
    # The sentence of the desk counts as the whole order, in both languages.
    assert "₹" not in first["ready"] and "650" in first["ready"] and "50" in first["ready"]
    turns += [["dubash", first["ready"]], ["supplier", "हाँ, सही है।"]]
    assert confirm(api, talk, turns=turns).json()["result"] == "MATCH"


def test_an_unclear_shop_is_not_asked_for_ever(api, db, task, held):
    talk = start_confirming(db, approve_offer(db, task, held), "text")
    turns = []
    for _ in range(3):
        turns += [["dubash", READ_IT], ["supplier", "Hello?"]]
        assert confirm(api, talk, turns=turns).json()["status"] == "READ_OUT"
    turns += [["dubash", READ_IT], ["supplier", "Hello?"]]
    assert confirm(api, talk, turns=turns).json()["status"] == "NOT_CLEAR"
    assert task_state(db) == "Confirming"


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
    confirm(api, talk)
    assert confirm(api, talk, seconds=5, **change).json()["result"] == "CHANGED"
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


@pytest.mark.parametrize(
    ("answer", "agrees"),
    [
        ("जी हाँ, सब सही है। 50 कुर्सियाँ 1 जनवरी तक भेज दूँगा।", True),
        ("Yes, all correct. ₹650 each.", True),
        ("हाँ, सही है। जल्दी confirm करो।", True),
        ("हाँ, सही है। जीएसटी और डिलीवरी शामिल है। यह आख़िरी दाम है।", True),
        ("Yes if you pay today", False),
        ("हाँ, delivery भी लगेगी", False),
        ("हाँ, advance पूरा देना होगा", False),
        ("अगले हफ़्ते मिलेगा, हाँ", False),
        ("Yes, that was the old price", False),
        ("ठीक है, देखता हूँ", False),
        ("हाँ, सब सही है। पहले payment करो, तभी dispatch होगा।", False),
        ("Yes, 50 only if you collect it", False),
    ],
)
def test_a_yes_with_anything_else_in_it_is_no_yes(api, db, task, held, answer, agrees):
    talk = start_confirming(db, approve_offer(db, task, held), "text")
    turns = [["dubash", READ_IT], ["supplier", answer]]
    reply = confirm(api, talk, turns=turns).json()
    assert (reply.get("result") == "MATCH") is agrees


@pytest.mark.parametrize(
    ("words", "claims"),
    [
        ("आपके order की पुष्टि हो गई है।", True),
        ("We have confirmed your order.", True),
        ("Consider it confirmed.", True),
        ("सौदा हो गया।", True),
        ("Is the order confirmed?", False),
        ("My customer has approved your offer.", False),
        ("Nothing is confirmed yet.", False),
    ],
)
def test_words_that_call_it_confirmed(words, claims):
    assert says_confirmed(words) is claims


@pytest.mark.parametrize(
    ("job", "item", "said"),
    [
        ("buy", "mixer grinder", "mixer grinder के 5 पीस"),
        ("buy", "kg of basmati rice", "5 किलो basmati rice"),
        ("repair", "repair of a geyser", "geyser की मरम्मत"),
        ("repair", "the repair of a ceiling fan", "ceiling fan की मरम्मत"),
        ("repair", "AC servicing", "AC की सर्विस"),
        ("repair", "plumbing", "plumbing"),
    ],
)
def test_the_hindi_read_out_names_the_order_in_hindi(job, item, said):
    day = date(2027, 1, 3)
    order = Approved(84000, 5, day, item, "Asha", Terms(), job_for(job, item))
    sentence = read_out(order)["Hindi"]
    assert f"Asha जी ने {said} के लिए" in sentence
    if job == "buy":
        assert says_whole_order(sentence, order)


@pytest.mark.parametrize(
    ("words", "agreed"),
    [
        ("Yes, that is right. It is ₹650 for one piece.", True),
        ("हाँ, सही है, एक का 650 रुपये।", True),
        ("Yes, one piece.", False),
        ("हाँ, एक पीस।", False),
        ("Yes, 650, but only one piece.", False),
    ],
)
def test_a_yes_may_name_the_price_of_one(words, agreed):
    day = date(2026, 12, 30)
    job = job_for("buy", "plastic chairs")
    order = Approved(65000, 50, day, "plastic chairs", "Asha", Terms(), job)
    assert agrees_to_all(words, order) is agreed
