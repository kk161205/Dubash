"""Faults that the hard tests found on 28 December, each with the words that caused it."""

# ruff: noqa: F401, F811 (`web` and `dubash` are fixtures)

import json
from datetime import date

import pytest
from test_assistant import dubash, wait
from test_tasks import READ, web

from dubash.api.tools import NO_OTHER_PRICE, ready_words
from dubash.assistant import asks_about_term
from dubash.chat import CLAIMS_REMOVED, promises_work
from dubash.conversations.small_talk import asks_elsewhere
from dubash.conversations.store import clearly_english, language_in_talk
from dubash.desk.offers import DeskReply, agrees
from dubash.desk.rules import Move
from dubash.desk.terms import Terms
from dubash.planner.days import day_relative
from dubash.planner.plan import make_plan
from dubash.reporter.report import _drawbacks

TODAY = date(2026, 12, 28)
LAST = {
    "item": "cotton tote bags", "quantity": 40, "job": "buy", "place": "Jaipur", "limit": "60",
    "best": "", "supplier": "", "day": "2026-12-28", "ended": "agreed",
}  # fmt: skip


@pytest.mark.parametrize(
    "words",
    [
        "same as last time please",
        "Repeat my last order",
        "the same order again",
        "pichli baar ki tarah",
        "पिछली बार जैसा ही चाहिए",
    ],
)
def test_the_same_as_last_time_starts_the_job(dubash, web, words):
    dubash.restore([], [{**LAST, "item": "steel bottles"}, LAST])
    dubash.hear(words)
    assert dubash.state == "working" and "cotton tote bags" in dubash.read[0]
    wait(dubash, web)


def test_the_same_again_without_an_earlier_job_starts_none(dubash, web):
    dubash.plans = [{**READ, "item": None, "quantity": None, "max_price_rupees": None}]
    dubash.hear("same as last time please")
    assert dubash.state != "working"


@pytest.mark.parametrize(
    ("text", "promise"),
    [
        ("Understood. I will look for the best offer again and check back with you.", True),
        ("ठीक है, मैं सप्लायरों से दाम पूछूँगी।", True),
        ("ठीक है, मैं सबसे अच्छा दाम ढूँढ रही हूँ।", True),
        ("Tell me how many you need, and I will ask the shops.", False),
        ("How many do you need?", False),
        ("I will remember that.", False),
        ("I am once again asking both shops.", True),
        ("Sure. I will ask them. Is there anything else?", True),
        ("Please wait a little.", True),
        ("I will not call anybody.", False),
        ("कितने चाहिए, बताइए, तो मैं दुकानों से पूछूँगी।", False),
    ],
)
def test_a_promise_without_work(text, promise):
    assert promises_work(text) is promise


def test_nobody_was_called_yet(dubash, web):
    dubash.remember(language="English")
    dubash.state, dubash._lacking = "asking", ["quantity"]
    dubash.hear("did you compare the shops?")
    assert dubash.line.text.startswith("I have called nobody yet.")
    assert "how many" in dubash.line.text


@pytest.mark.parametrize("read", [5, 6, 60, 120, None])
@pytest.mark.parametrize(
    ("words", "limit", "quantity", "price"),
    [
        ("5 dozen kele chahiye, 60 rupaye dozen tak", 60, 60, "5"),
        ("Need 5 dozen bananas, max 60 per dozen", 60, 60, "5"),
        ("3 darjan ande, 90 rupaye darjan", 90, 36, "7.50"),
        ("तीन दर्जन अंडे, 90 रुपये दर्जन", 90, 36, "7.50"),
        ("paanch darjan ande, nabbe rupaye darjan", 90, 60, "7.50"),
        ("12 dozen eggs, 90 a dozen", 90, 144, "7.50"),
        ("half dozen eggs, at most 8 each", 8, 6, "8"),
        ("5 dozen eggs, a dozen for 90", 450, 60, "7.50"),
    ],
)
def test_prices_by_the_dozen(web, words, limit, quantity, price, read):
    said = {**READ, "item": "food", "quantity": read, "max_price_rupees": limit}
    web.llm.answer = lambda *_, **__: json.dumps(said)
    card = make_plan(web.llm, words, TODAY)
    assert (card.quantity, card.max_price_rupees) == (quantity, price)


def test_a_later_number_wins_over_the_dozens(web):
    said = {**READ, "item": "eggs", "quantity": 40, "max_price_rupees": 8}
    web.llm.answer = lambda *_, **__: json.dumps(said)
    card = make_plan(web.llm, "5 dozen eggs, 90 a dozen\nmake it 40 pieces, 8 each", TODAY)
    assert (card.quantity, card.max_price_rupees) == (40, "8")


def test_a_short_question_about_a_term_is_answered_in_code(dubash, web):
    dubash.remember(language="Hindi")
    dubash.hear("कुर्सियाँ चाहिए")
    wait(dubash, web)
    dubash.hear("aur warranty?")
    assert "वारंटी" in dubash.line.text and dubash.state == "deciding"
    assert asks_about_term("with a warranty please") is None


@pytest.mark.parametrize(
    ("words", "language"),
    [
        ("475 final, lena hai to lo", "Hindi"),
        ("chaar sau assi each", "Hindi"),
        ("pakka", "Hindi"),
        ("do din lagenge", "Hindi"),
        ("sabse sasta kaun tha?", "Hindi"),
        ("The main branch is closed today.", "English"),
        ("It has to be paid in advance.", "English"),
        ("Yes, that is right.", "English"),
    ],
)
def test_a_line_without_a_clear_sign_keeps_the_language(words, language):
    assert language_in_talk(words, ["जी हाँ, बताइए।"]) == language


def test_the_buyers_language_stays_too(dubash, web):
    dubash.remember(language="Hindi")
    dubash.hear("sabse sasta?")
    assert dubash.about()["language"] == "Hindi"


def test_a_tap_stays_a_tap_in_the_users_words(web):
    read = {**READ, "job": "repair", "item": "nala leak repair", "item_spoken": "nala leak"}
    web.llm.answer = lambda *_, **__: json.dumps(read)
    card = make_plan(web.llm, "mera nal leak ho raha hai", TODAY)
    assert card.item_spoken == "nal leak" and "tap" in card.item


def test_no_other_shop_is_made_up():
    answer = DeskReply(Move.ASK_LOWER, "", None, "जी, 90 रुपये हो पाएगा?", "Could you do 90?")
    words = "कहीं और कितने में मिल रहा है?"
    assert asks_elsewhere(words)
    words = "kitna mil raha hai aur kahin?"
    said = ready_words(answer, words, "Dana", True, "मैं और जगह भी देख रही हूँ।", "Hindi", False)
    assert said.startswith(NO_OTHER_PRICE["Hindi"]) and "90" in said


@pytest.mark.parametrize(
    ("words", "day"),
    [
        ("do din lagenge", 30),
        ("3 din mein mil jayega", 31),
        ("दो दिन लगेंगे", 30),
        ("It takes 2 days", 30),
        ("7 days replacement", None),
        ("30 din ki warranty", None),
    ],
)
def test_so_many_days(words, day):
    assert day_relative(words, TODAY) == (day and date(2026, 12, day))


@pytest.mark.parametrize(
    ("text", "claims"),
    [
        ("I have removed Sharma Store from the list.", True),
        ("Okay, I'll take Sharma Store off the list.", True),
        ("I will leave Sharma Store out.", True),
        ("ठीक है, मैं Sharma Store को छोड़ देती हूँ।", True),
        ("Sharma Store has been dropped.", True),
        ("शर्मा स्टोर को लिस्ट से हटा दिया है।", True),
        ("The offer from Sharma Store is still open.", False),
        ("They dropped their price by ₹20.", False),
    ],
)
def test_a_shop_is_never_said_to_be_removed(text, claims):
    assert bool(CLAIMS_REMOVED.search(text)) is claims


def test_pakka_is_a_yes():
    assert agrees("pakka") and agrees("haan pakka") and not agrees("pakka nahi hai")


def test_a_drawback_is_said_of_its_shop():
    facts = {
        "job": "buy",
        "best offer": {"name": "Sharma Store", "terms": Terms(bill=True, brand="Local")},
        "instead": {
            "name": "City Traders",
            "in the end": "₹30",
            "more": 200,
            "terms": Terms(gst="included", bill=True),
        },
    }
    said = _drawbacks(facts, False)
    assert said.startswith("But Sharma Store has a local brand. City Traders comes to ₹30")
    assert said.endswith("and said nothing about the brand.")
