"""Dubash goes back to a supplier at the time it asked for."""

from datetime import datetime, timedelta

import pytest

from dubash.clock import INDIA, now, spoken_time, to_text
from dubash.desk.brief import build_brief
from dubash.desk.follow_ups import due_follow_ups, keep_promise, plan_follow_up, read_time
from dubash.reporter.report import CALL_AGAIN, gather_facts, in_hindi
from dubash.suppliers.cards import load_card
from dubash.voice_check import saved_talk

# Friday, 3 in the afternoon.
FRIDAY = datetime(2026, 12, 25, 15, 0, tzinfo=INDIA)


@pytest.mark.parametrize(
    ("words", "due"),
    [
        ("call me at 4", (25, 16, 0)),
        ("शाम को", (25, 18, 0)),
        ("today at 6 in the evening", (25, 18, 0)),
        ("कल सुबह 11 बजे", (26, 11, 0)),
        ("tomorrow at 11 am", (26, 11, 0)),
        ("at 11", (26, 11, 0)),
        ("परसों दोपहर", (27, 13, 0)),
        ("Monday 4:30 pm", (28, 16, 30)),
        ("पाँच मिनट बाद", (25, 15, 5)),
        ("in 10 minutes", (25, 15, 10)),
        ("after an hour", (25, 16, 0)),
        ("आधे घंटे में", (25, 15, 30)),
        ("कल चार बजे", (26, 16, 0)),
    ],
)
def test_a_time_is_read_in_code(words, due):
    assert read_time(words, FRIDAY) == datetime(2026, 12, *due, tzinfo=INDIA)


@pytest.mark.parametrize("words", ["later", "जब भीड़ कम हो", "today at 2 pm"])
def test_no_time_or_a_past_time_gives_no_follow_up(words):
    assert read_time(words, FRIDAY) is None


def test_the_time_is_said_simply():
    assert spoken_time(FRIDAY) == "25 December, 3:00 pm"


def row(db, talk):
    return db.execute("SELECT * FROM conversations WHERE id = ?", (talk,)).fetchone()


@pytest.fixture
def busy_talk(db, task, new_talk, api):
    """A supplier who asked for a call in ten minutes."""
    talk = new_talk("Shop A")
    db.execute(
        "INSERT INTO task_contacts VALUES (?, ?, 1, 'supplier_4')",
        (task, row(db, talk)["contact_id"]),
    )
    body = {"conversation_id": talk, "time": "in 10 minutes"}
    assert api.post("/tools/save_best_time", json=body).json()["status"] == "SAVED"
    db.execute("UPDATE conversations SET outcome = 'busy', state = 'finished'")
    db.execute("UPDATE tasks SET state = 'NoGoodOffer'")
    return talk


def test_it_waits_for_the_time_and_the_task(db, busy_talk):
    in_time = now() + timedelta(minutes=11)
    assert due_follow_ups(db, now()) == []
    assert len(due_follow_ups(db, in_time)) == 1
    db.execute("UPDATE tasks SET state = 'Confirming'")
    assert due_follow_ups(db, in_time) == []
    db.execute("UPDATE tasks SET state = 'Cancelled'")
    assert due_follow_ups(db, in_time) == []


def test_a_newer_time_replaces_the_older_one(db, busy_talk):
    plan_follow_up(db, row(db, busy_talk), "in 2 hours")
    states = [follow["state"] for follow in db.execute("SELECT state FROM follow_ups")]
    assert sorted(states) == ["dropped", "waiting"]


def test_a_call_that_is_far_too_late_is_not_made(db, busy_talk):
    assert due_follow_ups(db, now() + timedelta(hours=3)) == []
    assert db.execute("SELECT state FROM follow_ups").fetchone()[0] == "missed"


def test_a_time_after_the_goods_are_needed_is_useless(db, new_talk):
    db.execute("UPDATE tasks SET needed_by = ?", (now().astimezone(INDIA).date().isoformat(),))
    assert not plan_follow_up(db, row(db, new_talk("Shop B")), "in 90 hours")


def test_the_report_promises_the_call(db, task, busy_talk):
    [fact] = gather_facts(db, task)["suppliers"]
    assert fact["result"] == "was busy" and fact[CALL_AGAIN]


def test_the_second_call_knows_about_the_first(db, task, busy_talk):
    assert "earlier" not in build_brief(db, busy_talk).shareable_facts
    db.execute(
        "INSERT INTO conversations (id, task_id, contact_id, kind, session_type, state, started_at)"
        " VALUES ('again', ?, ?, 'quote', 'text', 'live', ?)",
        (task, row(db, busy_talk)["contact_id"], to_text(now())),
    )
    assert "asked you to call again" in build_brief(db, "again").shareable_facts
    # The report shows only the newer talk.
    assert len(gather_facts(db, task)["suppliers"]) == 1


def test_the_busy_supplier_has_prices_the_second_time():
    assert load_card("supplier_4").pricing is None
    assert load_card("supplier_4", again=True).pricing.floor == 64000


def test_hindi_reports_have_hindi_dates():
    assert in_hindi("25 December, 6:55 pm") == "25 दिसंबर, शाम 6:55 बजे"
    assert in_hindi("26 December, 11:00 am") == "26 दिसंबर, सुबह 11 बजे"


@pytest.mark.parametrize(
    ("turns", "planned"),
    [
        ([("dubash", "ठीक है जी, मैं पाँच मिनट बाद call करता हूँ। नमस्ते।")], True),
        ([("supplier", "Call again after five minutes."), ("dubash", "Sure, I will call.")], True),
        ([("supplier", "पाँच मिनट बाद फ़ोन करना।"), ("dubash", "जी, मैं फ़ोन करूँगा।")], True),
        ([("dubash", "Shall I call you in five minutes?")], False),
        ([("dubash", "Thank you, I will call you later.")], False),
        ([("supplier", "I sell 12 chairs a day."), ("dubash", "I will tell them. Bye.")], False),
        ([("supplier", "Call in five minutes."), ("dubash", "No, it is fine. Goodbye.")], False),
    ],
)
def test_a_promise_is_kept_although_the_agent_forgot_its_tool(db, task, new_talk, turns, planned):
    """From a voice talk: Dubash promised a call in five minutes and saved nothing."""
    talk = new_talk("Shop A")
    db.execute("UPDATE conversations SET outcome = 'busy', state = 'finished'")
    for at, (speaker, words) in enumerate(turns):
        db.execute(
            "INSERT INTO turns (id, conversation_id, speaker, language, text, heard_text,"
            " start_ms, end_ms, interrupted) VALUES (?, ?, ?, 'Hindi', ?, ?, ?, ?, 0)",
            (f"turn_{at}", talk, speaker, words, words, at * 1000, at * 1000 + 900),
        )
    assert saved_talk(db, talk).promise_lost is planned
    assert keep_promise(db, talk) is planned
    assert saved_talk(db, talk).promise_lost is False
    waiting = db.execute("SELECT COUNT(*) FROM follow_ups WHERE state = 'waiting'").fetchone()[0]
    assert waiting == planned
    # A second look must not plan a second call.
    assert keep_promise(db, talk) is False
