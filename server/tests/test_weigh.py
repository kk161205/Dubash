"""A wish for less keeps every offer, and questions about the offers are answered from them."""

# ruff: noqa: F401, F811 (`web` and `dubash` are fixtures)

import json
import re
from datetime import date

import pytest
from test_assistant import WHOLE, dubash, wait
from test_tasks import READ, web

from dubash.assistant import job_in_words
from dubash.desk.brief import build_brief
from dubash.desk.offers import best_offers, confirmed_offers, second_opening
from dubash.desk.terms import Needs, Terms
from dubash.planner.plan import make_plan
from dubash.suppliers.brain import SupplierBrain
from dubash.suppliers.cards import load_card
from dubash.weigh import (
    Question,
    answer,
    offers_to_weigh,
    picked,
    price_wished,
    question_about,
    wants_less,
)


@pytest.mark.parametrize(
    ("words", "less"),
    [
        ("Can you get it for 40?", True),
        ("ask them if they can do a bit less", True),
        ("Yes, but ask for less", True),
        ("thoda kam karwao", True),
        ("40 mein milega?", True),
        ("थोड़ा और कम करवा दो", True),
        ("No, that is too expensive", True),
        ("At most 600", True),
        ("600 se zyada nahi", True),
        ("no, 600", True),
        ("500 dunga bas", True),
        ("600 chairs instead", False),
        ("make it 700", False),
        ("get me 40 chairs instead", False),
        ("kam se kam 60 chahiye", False),
        ("Can you get it in 3 days?", False),
        ("my limit is 900 now", False),
        ("Can you get a cheaper brand?", False),
        ("why is it cheaper?", False),
        ("What about the warranty?", False),
    ],
)
def test_a_wish_for_less(words, less):
    assert wants_less(words, 680_00) is less


def test_the_price_that_they_wish():
    assert price_wished("Can you get it for 40?") == 40_00
    assert price_wished("get it in 3 days") is None


NAMES = ["Sharma Store", "City Traders"]


@pytest.mark.parametrize(
    ("words", "asked"),
    [
        ("Why this one?", ("why", None)),
        ("why did you pick Sharma", ("why", "Sharma Store")),
        ("Why not City Traders?", ("why_not", "City Traders")),
        ("सिटी क्यों नहीं?", ("why_not", "City Traders")),
        ("sabse sasta kaun tha?", ("cheapest", None)),
        ("which is the cheapest?", ("cheapest", None)),
        ("How did you compare them?", ("compare", None)),
        ("yahi kyun chuna?", ("why", None)),
        ("find me the cheapest one", None),
        ("Yes, go ahead", None),
        ("I need 50 chairs", None),
        ("ask City Traders for less", None),
    ],
)
def test_questions_about_the_offers(words, asked):
    assert question_about(words, NAMES) == (asked and Question(*asked))


def offer(name, price, terms=None, problems=(), all_in=None):
    return {
        "id": name,
        "name": name,
        "price_paise": price * 100,
        "all_in_paise": (all_in or price) * 100,
        "terms": terms or Terms(gst="included", delivery="included", bill=True),
        "problems": list(problems),
        "delivery_date": "2027-01-01",
    }


def test_the_answers_hold_only_saved_prices():
    offers = [
        offer("Gupta Traders", 600, Terms(bill=False), ["no_bill"]),
        offer("Sharma Store", 630),
        offer("City Traders", 610, all_in=720),
    ]
    english, hindi = answer(
        Question("cheapest"), offers, ["Verma Stores"], "Sharma Store", 700_00, False
    )
    assert english.startswith("The lowest price in the end is from Gupta Traders, at ₹600 each")
    assert "gives no GST bill, and you need that" in english and "Sharma Store first" in english
    assert "Gupta Traders" in hindi and "₹600" in hindi
    english, _ = answer(Question("why"), offers, ["Verma Stores"], "Sharma Store", 700_00, False)
    assert "above your limit" in english and "Verma Stores gave no price" in english
    english, _ = answer(
        Question("why_not", "City Traders"), offers, [], "Sharma Store", 900_00, False
    )
    assert "City Traders comes to ₹720 each, ₹90 more" in english


def test_a_wish_for_less_calls_the_best_again_and_keeps_the_offers(dubash, web, db):
    dubash.hear("chairs")
    wait(dubash, web)
    first, task = dubash._offer, dubash.task
    before = {row["id"] for row in confirmed_offers(db, task)}
    dubash.hear("Can you get it for 40?")
    assert dubash.task == task and dubash.state == "working"
    assert "stays open" in dubash.line.text
    wait(dubash, web)
    assert dubash.state == "deciding" and dubash._offer
    assert "again" in dubash.line.text and "Nobody will do it for ₹40." in dubash.line.text
    again = db.execute(
        "SELECT COUNT(*) FROM conversations WHERE improves_offer IS NOT NULL"
    ).fetchone()[0]
    assert again == 2
    # One offer for each shop, and the first ones are still valid.
    assert len(confirmed_offers(db, task)) == len(before) == 4
    assert db.execute("SELECT valid FROM offers WHERE id = ?", (first,)).fetchone()[0] == 1
    # The user's highest price is unchanged, and no supplier heard the wish.
    assert db.execute("SELECT max_price_paise FROM tasks").fetchone()[0] == 700_00
    for _ in range(2):
        dubash.hear("a bit less please")
        wait(dubash, web)
    assert dubash.state == "deciding" and "second time" in dubash.line.text
    # The scripted Dubash reads out the price that they came down to.
    agreed = db.execute("SELECT price_paise FROM offers WHERE id = ?", (dubash._offer,)).fetchone()
    web.llm.price = web.llm.confirm_price = agreed["price_paise"] // 100
    dubash.hear("Yes, go ahead.")
    wait(dubash, web)
    assert dubash.state == "done"


def test_the_second_call_knows_the_offer(dubash, web, db):
    dubash.hear("chairs")
    wait(dubash, web)
    dubash.hear("a bit less please")
    wait(dubash, web)
    row = db.execute("SELECT id FROM conversations WHERE improves_offer IS NOT NULL").fetchone()
    facts = build_brief(db, row["id"]).shareable_facts
    assert (
        "second call" in facts and "680 rupees" in facts and "asked you to call again" not in facts
    )
    assert "700" not in facts


def test_a_failed_second_call_loses_nothing(dubash, web, db, monkeypatch):
    dubash.hear("chairs")
    wait(dubash, web)
    best = dubash._offer

    def broken(conversation, *_, **__):
        web.manager._interrupted(conversation)

    monkeypatch.setattr(web.manager, "_talk", broken)
    dubash.hear("ask them for a little less")
    wait(dubash, web)
    assert dubash.state == "deciding" and dubash._offer == best
    assert "got no answer" in dubash.line.text and "₹680" in dubash.line.text
    assert all(step["price_paise"] for step in dubash._steps() if step["who"] != "shops")


def test_questions_do_not_disturb_the_offer(dubash, web):
    dubash.hear("chairs")
    wait(dubash, web)
    best = dubash._offer
    for words in ("why this one?", "which was the cheapest?", "how did you compare them?"):
        dubash.hear(words)
        assert "₹680" in dubash.line.text and "Shall I go ahead" in dubash.line.text
        assert dubash.state == "deciding" and dubash._offer == best


def test_a_repeat_keeps_every_must_have(dubash, web, db):
    dubash.restore(
        [],
        [
            {
                "item": "plastic chairs", "quantity": 50, "job": "buy", "place": "Jaipur",
                "limit": "700", "best": "", "supplier": "", "day": "2026-12-20", "ended": "agreed",
                "needs": {"bill": True, "warranty_months": 6, "brand": None, "delivery": False},
                "facts": ["With arms"],
            }
        ],
    )  # fmt: skip
    dubash._again, dubash._repeats = True, dubash.memory()["jobs"][0]
    dubash._request("the same as last time")
    needs, facts = db.execute("SELECT needs, shareable_facts FROM tasks").fetchone()
    assert Needs(**json.loads(needs)) == Needs(bill=True, warranty_months=6)
    assert "With arms" in facts
    assert "with a GST bill and a warranty of 6 months" in job_in_words(
        dubash.memory()["jobs"][0], True
    )
    wait(dubash, web)


def test_the_supplier_remembers_its_offer():
    card = load_card("supplier_1")
    brain = SupplierBrain(card, None, date(2026, 12, 25))
    floor = brain.prices._lowest
    offered = floor + 2 * card.pricing.step
    brain.called_again(offered, date(2027, 1, 1))
    assert brain.prices.current == offered
    brain._bargain("क्या इससे थोड़ा कम हो सकता है?")
    assert floor <= brain.prices.current < offered
    brain.called_again(floor - 100, date(2027, 1, 1))
    assert brain.prices.asked_for_less() == floor - 100


def test_the_second_call_opens_with_the_one_thing_it_is_for(dubash, web, db):
    dubash.hear("chairs")
    wait(dubash, web)
    dubash.hear("a bit less please")
    wait(dubash, web)
    row = db.execute("SELECT id FROM conversations WHERE improves_offer IS NOT NULL").fetchone()
    said = second_opening(db, row["id"])
    assert "the AI assistant" in said["English"] and "recorded" in said["English"]
    assert "680 rupees" in said["English"]
    assert "रिकॉर्ड" in said["Hindi"] and "AI" in said["Hindi"] and "680" in said["Hindi"]
    assert "700" not in said["English"] + said["Hindi"]
    first = db.execute("SELECT id FROM conversations WHERE improves_offer IS NULL").fetchone()
    assert second_opening(db, first["id"]) is None
    # A shop that offers more hears the lower real price, and never whose it is.
    db.execute(
        "UPDATE offers SET price_paise = 72000 WHERE id ="
        " (SELECT improves_offer FROM conversations WHERE id = ?)",
        (row["id"],),
    )
    said = second_opening(db, row["id"])
    assert re.search(r"another shop offers 6[5-8]0 rupees", said["English"])
    assert "720" in said["Hindi"]
    assert not any(name in said["English"] for name in NAMES)


def test_a_small_rival_price_is_heard():
    brain = SupplierBrain(load_card("supplier_1"), None, date(2026, 12, 25))
    heard = "आपने एक का 30 रुपये बताया था, दूसरी दुकान 28 रुपये में देती है"
    assert sorted(brain._amounts(heard)) == [28_00, 30_00]
    assert brain._amounts("₹28 for 40 pieces by 1 January") == [28_00]
    assert brain._amounts("It is 27.5 rupees") == [27_50]


@pytest.mark.parametrize(
    ("words", "delivery"),
    [
        ("40 bags for our shop in Jaipur", False),
        ("40 bags, delivered to my shop", True),
        ("40 bag chahiye, dukaan tak pahuncha dena", True),
        ("40 बैग चाहिए। घर पर भेज देना", True),
        ("40 बैग चाहिए।", False),
    ],
)
def test_a_place_is_no_wish_for_delivery(web, words, delivery):
    read = json.dumps({**READ, "needs_delivery": True})
    web.llm.answer = lambda *_, **__: read
    assert make_plan(web.llm, words, date(2026, 12, 25)).needs.delivery is delivery


@pytest.mark.parametrize(
    ("words", "asks"),
    [
        ("40 chairs, a warranty would be nice", True),
        ("40 कुर्सियाँ, वारंटी हो तो अच्छा है", True),
        ("40 chairs", False),
    ],
)
def test_a_wish_for_a_warranty_is_kept(web, words, asks):
    web.llm.answer = lambda *_, **__: json.dumps(READ)
    needs = make_plan(web.llm, words, date(2026, 12, 25)).needs
    assert needs.asks_warranty is asks and needs.warranty_months is None


def test_a_cheaper_offer_is_not_called_about_as_good():
    offers = [
        offer("Sharma Store", 835, Terms(gst="included", warranty_months=6)),
        offer("City Traders", 795, Terms(gst="included", warranty_months=6)),
    ]
    asked = Question("why_not", "City Traders")
    english, hindi = answer(asked, offers, [], "Sharma Store", 900_00, False)
    assert "City Traders comes to ₹795 each, ₹40 less." in english
    assert "₹40 कम" in hindi and "as good" not in english


def test_a_dearer_offer_says_what_the_money_buys():
    offers = [
        offer("Sharma Store", 225),
        offer("City Traders", 245, Terms(gst="included", bill=True, warranty_months=1)),
    ]
    english, hindi = answer(Question("why"), offers, [], "Sharma Store", 300_00, False)
    assert "City Traders comes to ₹245 each, ₹20 more, but gives 1 month of warranty." in english
    assert "पर 1 महीने की वारंटी के साथ" in hindi


@pytest.mark.parametrize(
    ("words", "shop"),
    [
        ("City Traders", "City Traders"),
        ("go with City Traders", "City Traders"),
        ("मुझे सिटी ट्रेडर्स वाला चाहिए", "City Traders"),
        ("the one with the warranty", "City Traders"),
        ("वारंटी वाला ले लो", "City Traders"),
        ("Sharma Store", None),
        ("not City Traders", None),
        ("why not City Traders", None),
        ("I want it in another city", None),
        ("does City Traders deliver on Sunday?", None),
        ("Ok, I'll take City Traders please", "City Traders"),
        ("go with City", "City Traders"),
        ("I will take City Traders", "City Traders"),
        ("City Traders pakka kar do", "City Traders"),
        ("will City Traders take the order", None),
        ("City Traders से ले लो", "City Traders"),
        ("I don't want City Traders", None),
        ("remove City Traders", None),
        ("take City Traders off the list", None),
        ("I never order from City Traders", None),
        ("I want City Traders to go lower", None),
        ("City Traders ko bolo final 220", None),
        ("want more from City Traders", None),
        ("Can City Traders confirm the warranty", None),
        ("Is City Traders better", None),
        ("City Traders ka order kab aayega", None),
        ("the one with the warranty is too expensive", None),
        ("City Traders or Sharma Store", None),
        ("yes", None),
    ],
)
def test_the_user_can_take_the_other_offer(words, shop):
    terms = Terms(gst="included", bill=True, warranty_months=1)
    offers = [offer("Sharma Store", 225), offer("City Traders", 245, terms)]
    found = picked(words, offers, "Sharma Store")
    assert (found and found["name"]) == shop


def test_another_offer_needs_its_own_yes(dubash, web, db):
    dubash.hear("chairs")
    wait(dubash, web)
    first = dubash._offer
    offers = best_offers(db, dubash.task)
    names = {one["id"]: one["name"] for one in offers_to_weigh(db, dubash.task)[0]}
    other = next(one["id"] for one in offers if one["id"] != first)
    dubash.hear(f"I prefer {names[other]}")
    assert dubash.state == "deciding" and dubash._offer == other
    assert f"Shall I go ahead with {names[other]}?" in dubash.line.text
    assert db.execute("SELECT COUNT(*) FROM approvals").fetchone()[0] == 0
    dubash.hear(f"Yes, {names[other]}")
    assert db.execute("SELECT offer_id FROM approvals").fetchone()[0] == other
