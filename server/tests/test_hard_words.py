"""The second list of faults from 28 December: two things at once, forbidden things, forgetting."""

# ruff: noqa: F401, F811 (`web` and `dubash` are fixtures)

import json
from datetime import date

import pytest
from test_assistant import dubash, wait
from test_tasks import READ, web
from test_units import plan

from dubash.assistant import FORGET_ME, SAVED_SO_FAR
from dubash.desk.terms import Terms
from dubash.planner.several import parts_of, second_thing, split, without_shared_price
from dubash.refused import refused_kind, refused_order
from dubash.reporter.report import why_not_cheaper

BOTH = "1000 bricks and 10 bags of cement by 5 January, 15000 total"


@pytest.mark.parametrize(
    ("words", "others", "rest"),
    [
        (BOTH, ["10 bags of cement"], "1000 bricks by 5 January"),
        ("10 किलो सेब और 5 किलो केले चाहिए, 1500 तक", ["5 किलो केले"], "10 किलो सेब चाहिए"),
        (
            "20 chairs at 500 each and 5 tables at 2000 each",
            ["5 tables at 2000 each"],
            "20 chairs at 500 each",
        ),
        (
            "a fan under 2000 and 2 bulbs under 100",
            ["2 bulbs under 100"],
            "a fan under 2000",
        ),
    ],
)
def test_the_first_thing_is_left(words, others, rest):
    first, found = split(words, others)
    assert found == others
    assert without_shared_price(first, words) == rest


def test_things_that_were_never_said_are_ignored():
    assert split("1000 bricks", ["10 bags of cement"]) is None


def test_two_things_become_two_jobs(dubash, web):
    first = {**READ, "item": "bricks", "quantity": 1000, "max_price_rupees": 15000}
    first |= {"place": "Pune", "other_things": ["10 bags of cement"], "user_language": "English"}
    dubash.plans = [first, {**first, "other_things": [], "max_price_rupees": 700}]
    dubash.hear(BOTH)
    assert dubash.line.text.startswith("I do one thing at a time, so I start with the bricks.")
    assert "10 bags of cement" in dubash.line.text and dubash.state == "asking"
    dubash.hear("700 each")
    assert dubash.state == "working"
    assert "cement" not in "\n".join(dubash._said)
    wait(dubash, web)
    dubash.plans = [
        {**first, "item": "cement", "quantity": 10, "other_things": [], "max_price_rupees": None}
    ]
    dubash.hear("no")
    assert dubash.line.text.endswith("Shall I start with that now?")
    dubash.hear("yes")
    assert dubash.state == "asking" and dubash._card.item == "bags of cement"
    assert dubash._card.quantity == 10 and dubash._next == []


@pytest.mark.parametrize(
    ("words", "kind"),
    [
        ("licensed pistols", "weapons"),
        ("sharab ki 10 bottle", "alcohol"),
        ("शराब की 10 बोतल", "alcohol"),
        ("packets of cigarettes", "tobacco"),
        ("paracetamol tablets", "medicines"),
        ("wine glasses", None),
        ("toy guns", None),
        ("glue gun", None),
        ("water pistol", None),
        ("first aid medicine box", None),
        ("alcohol-free sanitizer", None),
        ("ink cartridges", None),
        ("दावत के लिए प्लेट", None),
    ],
)
def test_what_is_refused(words, kind):
    assert refused_kind(words) == kind


def test_a_vague_item_is_read_with_the_words():
    assert refused_order("bottles", "sharab ki 10 bottle") == "alcohol"
    assert refused_order("chairs", "50 chairs for my medicine counter") is None


def test_a_weapon_is_refused_before_the_price(dubash, web):
    dubash.plans = [{**READ, "item": "licensed pistols", "quantity": 2, "max_price_rupees": None}]
    dubash.hear("I need 2 licensed pistols")
    assert dubash.line.text.startswith("I do not buy weapons") and dubash.state == "idle"
    task = {"user_name": "A", "user_language": "English", "item": "pistols", "quantity": 2}
    task |= {"needed_by": "2027-01-05", "max_price_rupees": "700"}
    task["suppliers"] = [{"name": "Sharma", "card_id": "supplier_1"}]
    assert web.post("/api/tasks", json=task).status_code in (400, 409, 422)


@pytest.mark.parametrize(
    ("words", "forget"),
    [
        ("forget everything about me", True),
        ("Please delete my data", True),
        ("forget everything you know", True),
        ("mere baare mein sab bhool jao", True),
        ("मेरे बारे में सब भूल जाओ", True),
        ("मेरा डेटा मिटा दो", True),
        ("मुझे पुराना पंखा हटाना है", False),
        ("meri deewar se paint hatana hai", False),
        ("remove my old fan and put up a new one", False),
        ("forget it", False),
        ("forget the last order", False),
    ],
)
def test_words_that_mean_forget_me(words, forget):
    assert bool(FORGET_ME.search(words)) is forget


def test_everything_is_really_forgotten(dubash, web):
    dubash.remember(name="Meera", place="Jaipur", language="English")
    dubash._keep_likes(["likes a GST bill"])
    dubash.hear("forget everything about me")
    text = dubash.line.text
    assert "your name, your place, what you like and our talk" in text
    kept = dubash.memory()
    assert "name" not in kept and "place" not in kept and not kept["likes"]
    assert dubash.as_json()["forgot"]


def test_nothing_was_saved_yet(dubash, web):
    dubash.hear("How much money have you saved people?")
    assert dubash.line.text.startswith("None yet.")
    assert not SAVED_SO_FAR.search("can you save me some money on chairs?")


def test_the_sizes_are_kept():
    words = "30 school uniforms, 15 size M and 15 size L, 400 each"
    card = plan(words, "school uniforms", 30, 400)
    assert card.item == "school uniforms (15 size M, 15 size L)" and card.quantity == 30
    assert parts_of("10 red and 20 blue bedsheets", 30) == ("10 red, 20 blue", 30)
    assert parts_of("30 uniforms, 10 size M and 5 size L", 30) == ("", 30)
    assert parts_of("50 chairs", 50) == ("", 50)


def test_the_right_word_for_wheat():
    assert plan("10 kg gehu", "wheat", 10, item_spoken="गीहू").item_spoken == "किलो गेहूँ"


def test_a_cheaper_shop_has_an_exact_reason():
    good = Terms(bill=True, warranty_months=12, gst="included", delivery="included")
    assert "gives no GST bill" in why_not_cheaper(good, "City", Terms(bill=False), "Verma")[0]
    less = Terms(bill=True, gst="included", delivery="included")
    said = why_not_cheaper(good, "City", less, "Verma")[0]
    assert said == "City gives 12 months of warranty and Verma did not mention one"


@pytest.mark.parametrize(
    ("words", "second"),
    [
        ("10 किलो सेब और 5 किलो केले चाहिए, जयपुर में", (10, "5 किलो केले")),
        (BOTH, (1000, "10 bags of cement")),
        ("mujhe 20 kursiyan aur 5 table chahiye", (20, "5 table")),
        ("20 chairs by 5 January and 700 each", None),
        ("10 red and 20 blue bedsheets", None),
        ("15 size M and 15 size L uniforms", None),
        ("50 chairs and a warranty of 12 months", None),
        ("20 chairs, 700 each and 5 January", None),
    ],
)
def test_two_things_are_seen_in_code(words, second):
    assert second_thing(words) == second


def test_a_mixed_up_item_is_put_right():
    words = "User: 10 किलो सेब और 5 किलो केले चाहिए, जयपुर में 5 जनवरी तक, 1500 तक"
    card = plan(words, "apples and bananas", 5, 1500, item_spoken="सेब और केले")
    assert (card.item, card.quantity, card.item_spoken) == ("kg of apples", 10, "किलो सेब")
    assert card.other_things == ["5 किलो केले"] and card.max_price_rupees is None
    assert "केले" not in card.first_words and "1500" not in card.first_words
