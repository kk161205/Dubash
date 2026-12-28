"""10 kg of rice are not 10 pieces of rice, and 20 litres of paint are not 20 cans."""

# ruff: noqa: F401, F811 (`web` and `dubash` are fixtures)

import json
from datetime import date

import pytest
from test_assistant import dubash, wait
from test_tasks import READ, web

from dubash.assistant import asks_the_day
from dubash.desk import lines
from dubash.desk.jobs import BUY, count_of, job_for
from dubash.desk.units import all_of, per_one, thing_of
from dubash.planner.days import day_relative
from dubash.planner.plan import INSTALLATION, make_plan
from dubash.suppliers import common, market

TODAY = date(2026, 12, 28)
ASKED = "\nDubash asked: is that one 20 litre can, or 20 litres in all, and what is the most"


class Model:
    def __init__(self, **read) -> None:
        self.read = {"job": "buy", "user_language": "English", "needed_by": "2027-01-05", **read}
        self.messages = []

    def answer(self, messages, **options) -> str:
        self.messages = messages
        return json.dumps(self.read)


def plan(words: str, item: str, quantity: int | None, price: float | None = None, **more):
    return make_plan(
        Model(item=item, quantity=quantity, max_price_rupees=price, **more), words, TODAY
    )


@pytest.mark.parametrize(
    ("words", "item", "read", "expected"),
    [
        ("10 kg basmati rice", "basmati rice", 10, ("kg of basmati rice", 10)),
        ("10 kg basmati rice", "10 kg basmati rice", 1, ("kg of basmati rice", 10)),
        ("das kilo chawal", "rice", 10, ("kg of rice", 10)),
        ("दस किलो चावल", "rice", 10, ("kg of rice", 10)),
        ("50 metres of blue cloth", "blue cloth", 50, ("metres of blue cloth", 50)),
        ("200 sq ft floor tiles", "floor tiles", 200, ("square feet of floor tiles", 200)),
        ("5 litre milk", "milk", 5, ("litres of milk", 5)),
        ("5 bags of cement 50 kg", "50 kg bags of cement", 5, ("bags of 50 kg cement", 5)),
        ("20 packet biscuit", "biscuit", 20, ("packets of biscuit", 20)),
        ("2 sets of plastic chairs", "plastic chairs", 2, ("sets of plastic chairs", 2)),
        # These are things, and not units.
        ("40 cotton bags", "cotton bags", 40, ("cotton bags", 40)),
        ("3 gift boxes", "gift boxes", 3, ("gift boxes", 3)),
        ("under 50 can you get 3 pens", "pens", 3, ("pens", 3)),
        # These are sizes.
        ("a 20 litre geyser", "geyser", 20, ("20 litre geyser", 1)),
        ("50 steel bottles of 1 litre", "steel bottles", 50, ("1 litre steel bottles", 50)),
        ("2.5 kg tomatoes", "tomatoes", 2, ("2.5 kg tomatoes", 1)),
        ("500 gram paneer", "paneer", 500, ("500 gram paneer", 1)),
        # What they said last counts.
        ("10 kg rice\nUser: make it 15 kg", "rice", 15, ("kg of rice", 15)),
    ],
)
def test_the_unit_is_kept(words, item, read, expected) -> None:
    card = plan(words, item, read)
    assert (card.item, card.quantity) == expected
    assert card.size_or_amount is None


@pytest.mark.parametrize(
    ("words", "item", "quantity", "read", "price"),
    [
        ("10 kg rice, max 120 per kg", "rice", 10, 120, "120"),
        ("10 kg rice, 120 rupaye kilo", "rice", 10, None, "120"),
        ("500 kg wheat, 2500 per quintal", "wheat", 500, 2500, "25"),
        ("2.5 kg tomatoes, 40 per kg", "tomatoes", 2, 40, "100"),
        ("500 gram paneer at 400 per kilo", "paneer", 500, 400, "200"),
    ],
)
def test_a_price_for_each_unit(words, item, quantity, read, price) -> None:
    assert plan(words, item, quantity, read).max_price_rupees == price


def test_paint_is_asked_about_once() -> None:
    words = "User: 20 litre white wall paint, 5000 tak"
    card = plan(words, "white wall paint", 20, 5000)
    assert (card.item, card.quantity) == ("20 litre white wall paint", 1)
    assert card.size_or_amount == "20 litre"
    can = plan(words + ASKED + "\nUser: one can", "white wall paint", 20, 5000)
    assert (can.item, can.quantity, can.size_or_amount) == (
        "20 litre can of white wall paint",
        1,
        None,
    )
    hindi = plan(words + ASKED + "\nUser: one can", "wall paint", 20, 5000, item_spoken="सफ़ेद पेंट")
    assert hindi.item_spoken == "20 लीटर का डिब्बा सफ़ेद पेंट"
    loose = plan(words + ASKED + "\nUser: 20 litres in all", "white wall paint", 20, 5000)
    assert (loose.item, loose.quantity) == ("litres of white wall paint", 20)


def test_the_users_own_words_have_the_unit_too() -> None:
    card = plan("10 किलो बासमती चावल", "basmati rice", 10, item_spoken="बासमती चावल")
    assert card.item_spoken == "किलो बासमती चावल"
    eggs = plan("तीन दर्जन अंडे", "eggs", 36, item_spoken="तीन दर्जन अंडे")
    assert (eggs.item_spoken, eggs.quantity) == ("अंडे", 36)


def test_putting_it_up_is_part_of_the_order() -> None:
    card = plan("2 ceiling fan lagwane hain", "ceiling fans", 2)
    assert card.item == f"ceiling fans {INSTALLATION}"
    assert plan("2 ceiling fans", "ceiling fans", 2).item == "ceiling fans"
    usual = common.find("buy", card.item)
    assert usual and usual.item == "ceiling fan"


def test_the_shop_hears_the_unit() -> None:
    rice = job_for("buy", "kg of basmati rice")
    english, hindi = lines.missing(True, 10, False, rice)
    assert "one kg cost" in english and "all 10 kg" in english
    assert "एक किलो का क्या दाम" in hindi and "पीस" not in hindi
    assert rice.each == "for each kg" and rice.price_name == "the price for one kg"
    assert rice.need(10, "kg of basmati rice") == "10 kg of basmati rice"
    assert rice.need(1, "bags of cement") == "1 bag of cement"
    assert rice.buys and job_for("buy", "plastic chairs") is BUY
    assert not job_for("repair", "the repair of a fan").buys


def test_the_words_around_a_price() -> None:
    assert per_one("chairs") == (" each", "एक के ")
    assert per_one("bags of cement") == (" for each bag", "एक बोरी के ")
    assert all_of(10, "kg of rice") == ("10 kg", "10 किलो")
    assert all_of(1, "metres of cloth")[0] == "1 metre"
    assert thing_of("kg of basmati rice") == "basmati rice"


def test_one_lot_is_not_one_thing() -> None:
    assert count_of(1, "2.5 kg tomatoes") == "2.5 kg tomatoes"
    assert count_of(1, "20 litre geyser") == "one 20 litre geyser"
    assert count_of(1, "20 लीटर गीज़र") == "एक 20 लीटर गीज़र"


def test_the_usual_price_is_for_one_unit() -> None:
    model = Model()
    model.read = {
        "like": "rice", "one_low": 80, "one_high": 120, "pack_pieces": 25, "pack_price": 2000,
        "cheapest": 50,
    }  # fmt: skip
    usual = market.guess(model, "buy", "kg of basmati rice", 10, [])
    assert usual.paise == 10000 and usual.sure
    assert "Sold by the kg" in model.messages[1]["content"]


@pytest.mark.parametrize(
    ("words", "about_the_day"),
    [
        ("can they deliver tomorrow?", True),
        ("kal tak mil sakta hai?", True),
        ("क्या कल डिलीवरी हो सकती है?", True),
        ("when can they deliver?", True),
        ("kab tak pahunchega", True),
        ("do they deliver?", False),
        ("is delivery free?", False),
        ("make it 60 chairs", False),
        ("call me tomorrow", False),
    ],
)
def test_a_question_about_the_day(words, about_the_day) -> None:
    assert asks_the_day(words, day_relative(words, TODAY)) is about_the_day


def test_each_shops_day_is_told(dubash, web, db) -> None:
    dubash.hear("50 chairs, 700 each, by 5 January")
    wait(dubash, web)
    assert dubash.state == "deciding"
    task = dubash.task
    dubash.hear("when can they deliver?")
    assert "can deliver by" in dubash.line.text and dubash.line.text.endswith("?")
    dubash.hear("can they deliver today?")
    assert dubash.line.text.startswith("Nobody has promised")
    assert "in the price" not in dubash.line.text
    assert dubash.state == "deciding" and dubash.task == task
    dubash.hear("which is the cheapest?")
    assert dubash._proposal is None  # A yes to this one is for the offer.
    dubash.hear("can they deliver today?")
    dubash.hear("yes")
    assert dubash.task != task and dubash.state == "working"
    day = db.execute("SELECT needed_by FROM tasks WHERE id = ?", (dubash.task,)).fetchone()
    assert day["needed_by"] == "2026-12-25"  # The fixture's today.
    wait(dubash, web)


def test_a_job_by_the_kilo(dubash, web) -> None:
    dubash.plans = [
        {**READ, "item": "basmati rice", "quantity": 10, "max_price_rupees": 700, "place": "Pune"}
    ]
    dubash.hear("10 kg basmati rice, max 700 per kg, by 5 January")
    assert "10 kg of basmati rice" in dubash.line.text
    assert "₹700 for each kg" in dubash.line.text
    wait(dubash, web)
    assert "for each kg" in dubash.line.text and "each kg each" not in dubash.line.text
