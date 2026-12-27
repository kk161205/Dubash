"""A limit that nobody would sell for is turned down before anybody is called."""

# ruff: noqa: F401, F811 (`web` and `dubash` are fixtures)

import json

import pytest
from test_assistant import WHOLE, dubash, wait
from test_order import reply_with, says
from test_tasks import CARD, web

from dubash.desk.sense import Sense, judge, meant_thousands, roughly
from dubash.suppliers.market import PriceUnknown


@pytest.mark.parametrize(
    ("limit", "usual", "count", "sense"),
    [
        (10, 80000, 1, Sense.HOPELESS),
        (20000, 80000, 1, Sense.VERY_LOW),
        (450, 700, 50, Sense.LOW),
        (700, 700, 50, Sense.FINE),
        (15000, 500, 30, Sense.LOOKS_LIKE_TOTAL),
        (5000, 500, 1, Sense.HIGH),
        (100000, 500, 30, Sense.HIGH),
    ],
)
def test_the_limit_is_judged_by_the_usual_price(limit, usual, count, sense):
    assert judge(limit * 100, usual * 100, count) is sense


def test_a_guess_does_not_look_exact():
    assert [roughly(paise) for paise in (12845000, 71250, 4530)] == [13000000, 71000, 4500]
    assert meant_thousands(7000, 8000000) == 7000000 and meant_thousands(1000, 8000000) is None


PHONE = {**WHOLE, "item": "iPhone", "quantity": 1}


@pytest.fixture
def phones(dubash, web):
    usual = web.llm.answer

    def answer(messages, **options):
        if messages[0]["content"].startswith("You know what things cost"):
            used = "used" in messages[1]["content"]
            low, high = (28000, 32000) if used else (78000, 82000)
            return json.dumps({"like": "it", "low": low, "high": high})
        return usual(messages, **options)

    web.llm.answer = answer
    return dubash


def nobody_was_called(db):
    return db.execute("SELECT COUNT(*) FROM conversations").fetchone()[0] == 0


def test_an_iphone_for_ten_rupees_calls_nobody(phones, web, db):
    phones.plans = [{**PHONE, "max_price_rupees": 10}]
    phones.hear("Buy me an iPhone in Jaipur for 10 rupees")
    assert phones.state == "asking" and phones.task is None and nobody_was_called(db)
    assert "about ₹80,000" in phones.line.text and "rough guess" in phones.line.text
    # Insisting does not help.
    phones.hear("yes")
    assert phones.task is None and nobody_was_called(db)
    # A new amount counts, even if the model still reads the old one.
    phones.hear("ok then 75000")
    assert phones.state == "working" and "₹75,000" in phones.line.text
    wait(phones, web)


def test_a_used_one_is_judged_by_its_own_price(phones, web, db):
    phones.plans = [{**PHONE, "max_price_rupees": 10}]
    phones.hear("an iPhone for 10 rupees")
    phones.plans = [{**PHONE, "item": "used iPhone", "max_price_rupees": 25000}]
    phones.hear("a used one is fine, 25000")
    assert phones.state == "working"
    wait(phones, web)


def test_seventy_may_mean_seventy_thousand(phones, web, db):
    phones.plans = [{**PHONE, "max_price_rupees": 70}]
    phones.hear("an iPhone, 70 max, in Jaipur")
    assert "Did you mean ₹70,000?" in phones.line.text and nobody_was_called(db)
    phones.hear("yes")
    assert phones.state == "working"
    assert db.execute("SELECT max_price_paise FROM tasks").fetchone()[0] == 7000000
    wait(phones, web)


def test_a_very_low_limit_is_asked_about_once(phones, web, db):
    phones.plans = [{**PHONE, "max_price_rupees": 20000}]
    phones.hear("an iPhone in Jaipur for 20000")
    assert "Shall I try anyway" in phones.line.text and nobody_was_called(db)
    phones.hear("yes")
    assert phones.state == "working"
    wait(phones, web)


def test_a_total_is_not_taken_for_the_price_of_one(dubash, web, db):
    dubash.plans = [{**WHOLE, "max_price_rupees": 35000, "shareable_facts": []}]
    dubash.hear("50 chairs in Jaipur, 35000 rupees")
    assert "for one, or for all 50" in dubash.line.text and nobody_was_called(db)
    dubash.hear("for all of them")
    assert dubash.state == "working", dubash.line.text
    assert db.execute("SELECT max_price_paise FROM tasks").fetchone()[0] == 70000
    wait(dubash, web)


def test_a_change_to_a_hopeless_limit_keeps_the_job(dubash, web):
    dubash.hear("50 chairs in Jaipur, 700 each")
    wait(dubash, web)
    task = dubash.task
    dubash.plans = [{**WHOLE, "max_price_rupees": 5}]
    reply_with(web, says("All right.", "details"))
    dubash.hear("Actually pay only 5 rupees for each one please")
    assert dubash.task == task and "nobody" in dubash.line.text.lower()


def test_the_form_refuses_it_too(web, db):
    task = web.post("/api/tasks", json={**CARD, "max_price_rupees": "5"}).json()["id"]
    reply = web.post(f"/api/tasks/{task}/approve-plan", json={})
    assert reply.status_code == 409 and "usually costs about ₹700" in reply.json()["detail"]
    assert nobody_was_called(db)


def test_an_unknown_price_does_not_stop_the_check(dubash, web, monkeypatch):
    def unknown(*_):
        raise PriceUnknown

    monkeypatch.setattr("dubash.assistant.usual_price", unknown)
    dubash.hear("50 chairs in Jaipur, 700 each")
    assert dubash.state == "working"
    wait(dubash, web)
