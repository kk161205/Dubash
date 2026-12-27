"""What follows the yes, and the first steps before it."""

# ruff: noqa: F401, F811 (`web` and `dubash` are fixtures)

import json

import pytest
from test_assistant import WHOLE, dubash, wait
from test_tasks import web

from dubash.finder.suppliers import Found
from dubash.order import enquiry, order_of, through, whatsapp


def test_the_order_and_the_enquiry(dubash, web, db, monkeypatch):
    shops = [Found("Sri Chairs", "+919845012345", "Jaipur", None, "https://sri.example", "sri")]
    monkeypatch.setattr("dubash.assistant.find_suppliers", lambda *asked, **more: shops)
    dubash.plans = [{**WHOLE, "needs_bill": True, "warranty_months": 12}]
    dubash.hear("50 plastic chairs in Jaipur, at most 700 each, with a GST bill")
    assert "50 plastic chairs, by" in dubash.line.text and "a GST bill" in dubash.line.text
    wait(dubash, web)
    shown = web.get(f"/api/tasks/{dubash.task}").json()
    text = shown["enquiry"]
    assert "I need 50 x plastic chairs" in text and "GST bill" in text and "12 months" in text
    # The highest price and an AI's price are never in a message for a real shop.
    assert "700" not in text and "680" not in text and "AI assistant" in text
    assert shown["shops"][0]["whatsapp"].startswith("https://wa.me/919845012345?text=Hello")
    assert shown["must_have"] == ["a GST bill", "a warranty of 12 months"]


def test_an_order_holds_only_what_was_said(db, task, new_talk, confirmed_offer):
    assert order_of(db, task) is None
    confirmed_offer(new_talk("Shop"), 680)
    db.execute("UPDATE tasks SET state = 'Agreed', user_language = 'English'")
    order = order_of(db, task)
    assert "Total with everything: ₹34,000 (₹680 x 50)" in order["text"]
    assert "AI, for practice" in order["text"] and "GST: in the price" in order["text"]
    assert "Warranty" not in order["text"] and "bill" not in order["text"]


@pytest.mark.parametrize(
    ("phone", "mobile"),
    [("+919845012345", True), ("+917971405450", False), ("+918045678901", False)],
)
def test_only_a_mobile_gets_whatsapp(phone, mobile):
    assert bool(whatsapp(phone, "Hello")) is mobile


def test_a_directory_number_is_labelled():
    assert through("https://www.indiamart.com/shop", "+919845012345") == "IndiaMART"
    assert through("https://shop.example", "+917971405450") == "a forwarding service"
    assert through("https://shop.example", "+919845012345") is None


REPAIR = {**WHOLE, "job": "repair", "item": "the repair of a geyser", "max_price_rupees": None}


def test_a_bare_amount_answers_the_question(dubash, web, db):
    dubash.plans = [REPAIR]
    dubash.hear("mere ghar ka geyser theek karwana hai, Indore")
    assert dubash.state == "asking" and "how many" not in dubash.line.text
    dubash.hear("800 tak")
    assert dubash.state == "working"
    assert db.execute("SELECT max_price_paise FROM tasks").fetchone()[0] == 80000
    wait(dubash, web)


def test_the_price_is_asked_at_most_twice(dubash, web, db):
    dubash.plans = [{**WHOLE, "max_price_rupees": None}]
    dubash.hear("I need 50 chairs in Jaipur")
    dubash.hear("for my coaching class")
    assert dubash.state == "asking"
    dubash.hear("students sit for three hours")
    assert dubash.state == "working" and "did not name a limit" in dubash.line.text
    wait(dubash, web)
    assert dubash.state == "deciding"
    assert web.get(f"/api/tasks/{dubash.task}").json()["max_price_paise"] is None


def test_somebody_who_does_not_know_the_price_is_not_asked_again(dubash, web):
    dubash.plans = [{**WHOLE, "max_price_rupees": None}]
    dubash.hear("I need 50 chairs in Jaipur")
    dubash.hear("I don't know, whatever is right")
    assert dubash.state == "working"
    wait(dubash, web)
