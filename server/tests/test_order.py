"""What follows the yes, and the first steps before it."""

# ruff: noqa: F401, F811 (`web` and `dubash` are fixtures)

import json

import pytest
from test_assistant import WHOLE, dubash, wait
from test_tasks import web

from dubash.finder.suppliers import Found
from dubash.order import enquiry, order_of, through, whatsapp
from dubash.requests import Busy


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
    assert web.get("/api/tasks/none/order").status_code == 404
    assert shown["must_have"] == ["a GST bill", "a warranty of 12 months"]


def test_an_order_holds_only_what_was_said(db, task, new_talk, confirmed_offer):
    assert order_of(db, task) is None
    confirmed_offer(new_talk("Shop"), 680)
    db.execute("UPDATE tasks SET state = 'Agreed', user_language = 'English'")
    order = order_of(db, task)
    assert "Total with everything: ₹34,000 (₹680 x 50)" in order["text"]
    assert order["agreed"]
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


def reply_with(web, *replies):
    """The chat model answers with these, one after the other."""
    usual, left = web.llm.answer, list(replies)

    def answer(messages, **options):
        if messages[0]["content"].startswith("You are Dubash, a personal assistant"):
            return json.dumps(left.pop(0) if len(left) > 1 else left[0])
        return usual(messages, **options)

    web.llm.answer = answer


def says(text: str, kind: str = "talk") -> dict:
    return {"kind": kind, "language": "English", "reply": text}


def test_a_yes_to_another_question_never_confirms_the_deal(dubash, web, db):
    dubash.hear("50 chairs in Jaipur, at most 700 each")
    wait(dubash, web)
    assert dubash.state == "deciding"
    reply_with(web, says("Nobody told me about a warranty. Shall I ask them about it?"))
    dubash.hear("I wonder how long they last, and what the warranty is like?")
    dubash.plans = [{**WHOLE, "warranty_months": 12}]
    dubash.hear("yes")
    assert dubash.state == "working"
    assert db.execute("SELECT COUNT(*) FROM approvals").fetchone()[0] == 0
    assert "Shall I ask them about it?" in dubash.read[-1]
    wait(dubash, web)


def test_a_yes_that_changes_nothing_is_asked_about(dubash, web, db):
    dubash.hear("50 chairs in Jaipur, at most 700 each")
    wait(dubash, web)
    reply_with(web, says("They look fine. Do you like red?"))
    dubash.hear("Which colour are they?")
    dubash.hear("yes")
    assert dubash.state == "deciding" and "Shall I go ahead with it?" in dubash.line.text
    assert db.execute("SELECT COUNT(*) FROM approvals").fetchone()[0] == 0
    dubash.hear("yes")
    assert dubash.state == "confirming"
    web.manager.wait(dubash.task)


def test_a_yes_after_no_offer_names_the_price(dubash, web):
    dubash.plans = [{**WHOLE, "max_price_rupees": 500}]
    dubash.hear("50 chairs in Jaipur, at most 500 each")
    wait(dubash, web)
    assert dubash.state == "asking"
    dubash.hear("theek hai kar do")
    assert "₹680" in dubash.line.text and "फिर पूछूँ" in dubash.line.text
    dubash.plans = [{**WHOLE, "max_price_rupees": 680}]
    dubash.hear("yes")
    assert dubash.state == "working"
    wait(dubash, web)


def test_a_day_answers_although_the_model_only_chats(dubash, web):
    dubash.plans = [REPAIR]
    reply_with(web, says("और बताइए।", "job"), says("जी, मैं दाम पूछ लूँगी।"))
    dubash.hear("mere ghar ka geyser theek karwana hai, Indore")
    dubash.plans = [{**REPAIR, "max_price_rupees": 800}]
    dubash.hear("kal subah")
    assert dubash.state == "working", dubash.line.text
    wait(dubash, web)


def test_a_job_waits_for_its_turn(dubash, web, monkeypatch):
    places = [Busy(), Busy(), None]

    def count(what):
        if what == "talk" and (refused := places.pop(0)):
            raise refused

    dubash.count = count
    monkeypatch.setattr("dubash.assistant.QUEUE_SECONDS", -1)
    dubash.hear("50 chairs in Jaipur, at most 700 each")
    assert dubash.state == "working" and "in about 2 minutes" in dubash.line.text
    dubash.look()
    assert dubash.task is None
    dubash.look()
    assert dubash.task
    wait(dubash, web)
    assert dubash.state == "deciding" and "three AI suppliers" in dubash.line.text
