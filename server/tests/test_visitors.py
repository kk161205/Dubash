"""The public website: strangers share our key, but never each other's data."""

from datetime import timedelta

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from test_tasks import CARD, Scripted

from dubash.clock import now, to_text
from dubash.db import connect
from dubash.main import create_app
from dubash.visitors import (
    A_DAY,
    FORGET_AFTER_SECONDS,
    MAKE_ROOM_AFTER_SECONDS,
    MAX_VISITORS,
    SAME_ADDRESS,
)


@pytest.fixture
def site(settings):
    settings.public_demo = settings.live_voice_enabled = True
    app = create_app(settings)
    app.state.llm = app.state.speech = Scripted()
    app.state.visitors._llm = app.state.visitors._speech = app.state.llm
    with TestClient(app):
        yield app


def visit(site):
    return TestClient(site, "https://dubash.example")


def start(person):
    task = person.post("/api/tasks", json=CARD).json()["id"]
    return task, person.post(f"/api/tasks/{task}/approve-plan", json={"session_type": "text"})


def visitor_of(site, person):
    return site.state.visitors.get(person.cookies["dubash_visitor"])


def test_a_stranger_can_run_a_whole_task_without_a_key(site):
    person = visit(site)
    assert person.get("/api/health").json()["public_demo"]
    task, reply = start(person)
    assert reply.status_code == 200
    visitor_of(site, person).manager.wait(task)
    shown = person.get(f"/api/tasks/{task}").json()
    assert shown["state"] == "AwaitingDealApproval" and shown["report"]


def test_a_visitor_does_not_wait_five_minutes_for_a_busy_supplier(site, monkeypatch):
    def promise(db, conversation):
        db.execute(
            "INSERT OR IGNORE INTO follow_ups (id, task_id, contact_id, session_type, due_at)"
            " SELECT 'f', task_id, contact_id, 'text', ? FROM conversations WHERE id = ?",
            (to_text(now() + timedelta(minutes=5)), conversation),
        )

    monkeypatch.setattr("dubash.conversations.manager.keep_promise", promise)
    person = visit(site)
    task, _ = start(person)
    visitor_of(site, person).manager.wait(task)
    db = connect(visitor_of(site, person).settings.database_path)
    due = db.execute("SELECT due_at FROM follow_ups").fetchone()["due_at"]
    db.close()
    assert due < to_text(now() + timedelta(seconds=30))


def test_visitors_never_see_each_others_tasks(site):
    first, second = visit(site), visit(site)
    task, _ = start(first)
    visitor_of(site, first).manager.wait(task)
    offer = first.get(f"/api/tasks/{task}").json()["good_offers"][0]
    second.get("/api/health")
    assert second.get(f"/api/tasks/{task}").status_code == 404
    assert second.post(f"/api/offers/{offer}/approve", json={}).status_code == 409
    assert second.post(f"/api/tasks/{task}/cancel", json={}).status_code == 409


def test_a_strange_cookie_cannot_choose_a_folder(site):
    person = visit(site)
    person.cookies.set("dubash_visitor", "../../secret")
    person.post("/api/tasks", json=CARD)
    folder = site.state.settings.data_path / "visitors"
    (made,) = folder.iterdir()
    assert made.resolve().parent == folder.resolve() and len(made.name) == 32


def test_voice_and_its_tools_are_closed(site):
    person = visit(site)
    assert person.get("/api/health").json()["live_voice_enabled"] is False
    assert person.post("/tools/record_offer", json={}).status_code in (404, 405)
    task = person.post("/api/tasks", json=CARD).json()["id"]
    reply = person.post(f"/api/tasks/{task}/approve-plan", json={"session_type": "voice"})
    assert reply.status_code == 409


def test_other_websites_may_not_act_for_a_visitor(site):
    person = visit(site)
    reply = person.post("/api/tasks", json=CARD, headers={"Origin": "https://evil.example"})
    assert reply.status_code == 403
    same = person.post("/api/tasks", json=CARD, headers={"Origin": "https://dubash.example"})
    assert same.status_code == 200


def test_each_visitor_and_each_address_has_a_daily_share(site):
    person = visit(site)
    for _ in range(A_DAY["plan"]):
        assert person.post("/api/plan", json={"text": "50 chairs"}).status_code == 200
    reply = person.post("/api/plan", json={"text": "50 chairs"})
    assert reply.status_code == 429 and "today's limit" in reply.json()["detail"]
    # A new cookie helps only until the shared connection has used its share too.
    codes = []
    for _ in range(A_DAY["plan"] * SAME_ADDRESS):
        codes.append(visit(site).post("/api/plan", json={"text": "50 chairs"}).status_code)
    assert codes.count(200) == A_DAY["plan"] * (SAME_ADDRESS - 1) and codes[-1] == 429


def test_only_a_few_tasks_run_at_once(site, monkeypatch):
    monkeypatch.setattr("dubash.visitors.MAX_TASKS_AT_ONCE", 0)
    _, reply = start(visit(site))
    assert reply.status_code == 429 and "busy for others" in reply.json()["detail"]


def test_a_visitors_own_job_never_blocks_a_change(site, monkeypatch):
    monkeypatch.setattr("dubash.visitors.MAX_TASKS_AT_ONCE", 1)
    visitors = site.state.visitors
    one, other = visitors.get("one"), visitors.get("other")
    monkeypatch.setattr(type(one.manager), "busy_alone", property(lambda self: self is one.manager))
    visitors.count("talk", "one", "here")
    with pytest.raises(HTTPException, match="busy for others"):
        visitors.count("talk", "other", "there")
    assert other.manager is not one.manager


def test_old_visitors_are_forgotten(site, monkeypatch):
    person = visit(site)
    person.post("/api/tasks", json=CARD)
    old = visitor_of(site, person)
    later = old.seen + FORGET_AFTER_SECONDS + 1
    site.state.visitors._clock = lambda: later
    visit(site).post("/api/tasks", json=CARD)
    assert not old.settings.data_path.exists()


def test_the_hosts_health_checks_are_not_visitors(site):
    for _ in range(MAX_VISITORS + 5):
        reply = visit(site).get("/api/health")
        assert reply.status_code == 200 and "set-cookie" not in reply.headers
    assert start(visit(site))[1].status_code == 200


def test_a_full_website_makes_room_for_new_people(site):
    first = visit(site)
    first.post("/api/tasks", json=CARD)
    for _ in range(MAX_VISITORS - 1):
        visit(site).post("/api/tasks", json=CARD)
    assert visit(site).post("/api/tasks", json=CARD).status_code == 503
    later = visitor_of(site, first).seen + MAKE_ROOM_AFTER_SECONDS + 1
    site.state.visitors._clock = lambda: later
    assert visit(site).post("/api/tasks", json=CARD).status_code == 200


def test_your_own_computer_has_no_visitors(api):
    assert "dubash_visitor" not in api.get("/api/health").headers.get("set-cookie", "")
