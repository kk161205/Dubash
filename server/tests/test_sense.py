"""A limit that nobody would sell for is turned down before anybody is called."""

# ruff: noqa: F401, F811 (`web` and `dubash` are fixtures)

import json
from datetime import date

import pytest
from test_assistant import WHOLE, dubash, wait
from test_order import reply_with, says
from test_tasks import CARD, web

from dubash.assistant import one_of
from dubash.chat import claims_work
from dubash.desk.offers import prices_given
from dubash.desk.sense import Sense, judge, meant_thousands, roughly
from dubash.planner.plan import make_plan, mentions_price
from dubash.suppliers.market import Estimate, PriceUnknown


@pytest.mark.parametrize(
    ("limit", "usual", "count", "sense"),
    [
        (10, 80000, 1, Sense.HOPELESS),
        (5, 160, 200, Sense.UNSURE),
        (8, 300, 300, Sense.UNSURE),
        (9, 6500, 2000, Sense.UNSURE),
        (15, 180, 100, Sense.UNSURE),
        (2, 280, 500, Sense.UNSURE),
        (10, 80000, 5, Sense.HOPELESS),
        (5, 160, 1, Sense.VERY_LOW),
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
            return json.dumps({"like": "it", "one_low": low, "one_high": high})
        return usual(messages, **options)

    web.llm.answer = answer
    return dubash


class Fixed:
    def __init__(self, card):
        self.card = card

    def answer(self, messages, **options):
        return json.dumps(self.card)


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
    dubash.plans = [{**WHOLE, "quantity": 1, "max_price_rupees": 5}]
    reply_with(web, says("All right.", "details"))
    dubash.hear("Actually pay only 5 rupees for each one please")
    assert dubash.task == task and "nobody" in dubash.line.text.lower()


def test_the_form_refuses_it_too(web, db):
    task = web.post("/api/tasks", json={**CARD, "quantity": 1, "max_price_rupees": "5"}).json()[
        "id"
    ]
    reply = web.post(f"/api/tasks/{task}/approve-plan", json={})
    assert reply.status_code == 409 and "usually costs about ₹630" in reply.json()["detail"]
    assert nobody_was_called(db)


def test_an_unknown_price_does_not_stop_the_check(dubash, web, monkeypatch):
    def unknown(*_):
        raise PriceUnknown

    monkeypatch.setattr("dubash.assistant.estimate", unknown)
    dubash.hear("50 chairs in Jaipur, 700 each")
    assert dubash.state == "working"
    wait(dubash, web)


def test_nobody_asks_how_many_when_not_even_one_can_be_bought(phones, web, db):
    """From a live try: Dubash asked how many iPhones for ₹10, and then forgot the ₹10."""
    phones.plans = [{**PHONE, "item": "phone", "quantity": None, "max_price_rupees": 10}]
    phones.hear("Buy me phones in Jaipur for 10 rupees")
    assert "rough guess" in phones.line.text and "how many" not in phones.line.text
    phones.plans = [{**PHONE, "item": "phone", "quantity": None, "max_price_rupees": None}]
    phones.hear("just try it please")
    assert phones.task is None and nobody_was_called(db)
    assert "rough guess" in phones.line.text or "most" in phones.line.text


def test_an_iphone_is_one_iphone(phones, web):
    phones.plans = [{**PHONE, "quantity": None, "max_price_rupees": 75000}]
    phones.hear("Buy me an iPhone in Jaipur, 75000 at most")
    assert phones.state == "working"
    wait(phones, web)
    assert one_of("ek naya iPhone chahiye", "iPhone 15") and not one_of("a few chairs", "chair")


@pytest.mark.parametrize(
    ("words", "item", "one"),
    [
        ("Need a refrigerator, 250 litre double door", "double door refrigerator", True),
        ("mujhe ek iphone 16 chahiye", "iPhone 16", True),
        ("a 250 litre double door refrigerator", "refrigerator", True),
        ("chairs, at most 700 for one chair", "chair", False),
        ("chair chahiye, ek chair ka 700", "chair", False),
        ("a dozen pens", "pens", False),
    ],
)
def test_a_thing_is_one_thing(words, item, one):
    assert one_of(words, item) is one


def test_a_guessed_slip_is_a_question(phones, web, db):
    """From a live try: "a phone, max 80" became two phones for ₹80,000, without a word."""
    phones.plans = [{**PHONE, "quantity": 2, "max_price_rupees": 80000}]
    phones.hear("Need an iPhone in Jaipur, max 80")
    assert "Did you mean ₹80,000?" in phones.line.text and nobody_was_called(db)
    phones.hear("yes")
    assert phones.state == "working"
    row = db.execute("SELECT quantity, max_price_paise FROM tasks").fetchone()
    assert tuple(row) == (1, 80000_00)
    wait(phones, web)


@pytest.mark.parametrize("read", [None, 25000])
def test_a_total_is_shared_out(dubash, web, db, read):
    dubash.plans = [{**WHOLE, "quantity": 50, "max_price_rupees": read, "shareable_facts": []}]
    dubash.hear("50 plastic chairs in Jaipur by 5 January, 25000 total")
    assert dubash.state == "working"
    assert db.execute("SELECT max_price_paise FROM tasks").fetchone()["max_price_paise"] == 50000
    wait(dubash, web)


@pytest.mark.parametrize(
    "words",
    [
        "Buy me an iPhone in Jaipur for 10 rupees",
        "I want an iPhone 16 for 10 rupees",
        "can you get me an iphone for ten rupees?",
        "Get me one iPhone, max ₹10",
        "an iPhone please, my budget is 10",
        "mujhe ek iPhone 16 chahiye 10 rupaye mein",
        "मुझे 10 रुपये में एक iPhone 16 चाहिए",
        "मुझे एक iPhone चाहिए, बजट 10 रुपये",
    ],
)
@pytest.mark.parametrize("read", [{"quantity": None, "max_price_rupees": None}, {}])
def test_an_iphone_for_ten_rupees_in_many_words(phones, db, words, read):
    """From a live try. The model sometimes leaves out a price that makes no sense."""
    phones.plans = [{**PHONE, "max_price_rupees": 10, "place": "Jaipur", **read}]
    phones.hear(words)
    assert phones.task is None and nobody_was_called(db)
    assert "80,000" in phones.line.text


@pytest.mark.parametrize(
    ("pieces", "pack", "low", "high", "sure"),
    [(1, 80000, 78000, 82000, True), (30, 210, 6, 8, True), (30, 210, 200, 220, False)],
)
def test_the_estimate_is_for_one_piece(pieces, pack, low, high, sure):
    read = Estimate(pack_pieces=pieces, pack_price=pack, one_low=low, one_high=high)
    assert read.for_one[1] is sure


def test_a_simple_kind_and_a_doubtful_estimate_are_not_refused():
    assert judge(700_00, 5200_00, 1, 500_00) is Sense.VERY_LOW
    assert judge(700_00, 5200_00, 60, 500_00) is Sense.UNSURE
    assert judge(10_00, 80000_00, 1, 45000_00) is Sense.HOPELESS
    assert judge(8_00, 7000_00, 1, 7000_00, sure=False) is Sense.UNSURE


def test_a_small_limit_is_not_every_small_number():
    assert not mentions_price("printed on 2 sides", 200) and mentions_price("₹2 each", 200)
    assert mentions_price("about 700", 70000)


def test_nobody_was_called_so_nothing_was_compared():
    """From a live try, after a refusal."""
    assert claims_work("I compared AI suppliers and the best I can do is that price.")
    assert claims_work("मैंने सप्लायरों से बात की।")
    assert not claims_work("I have not called anybody yet. Shall I find the best price?")


def test_a_clear_request_starts_whatever_the_model_calls_it(phones, web):
    """From a live try: "max 5000" for a gold coin got only polite words."""
    phones.plans = [{**PHONE, "max_price_rupees": 75000}]
    reply_with(web, says("Understood. I will move only when you say so.", "talk"))
    phones.hear("Need an iPhone in Jaipur by next Friday, max 75000")
    assert phones.state == "working"
    wait(phones, web)


def test_words_that_the_model_loses():
    llm = Fixed({**PHONE, "item": "table", "quantity": 10, "needed_by": None})
    card = make_plan(llm, "আমার কাল ১০টা টেবিল ফ্যান লাগবে", date(2026, 12, 28))
    assert card.item == "table fan" and card.needed_by == date(2026, 12, 29)
    llm = Fixed({**PHONE, "needed_by": "2027-01-04"})
    card = make_plan(llm, "a second hand iPhone by tomorrow", date(2026, 12, 28))
    assert card.item == "used iPhone" and card.needed_by == date(2026, 12, 29)


def test_ten_rupees_in_words():
    assert prices_given("an iphone for ten rupees") == {1000}
    assert prices_given("मुझे दस रुपये में फ़ोन चाहिए") == {1000}
    assert prices_given("six hundred ten rupees") == {61000}


def test_a_size_stays_with_the_item():
    llm = Fixed({**PHONE, "item": "gold coin", "shareable_facts": []})
    card = make_plan(llm, "Need a 10 gram gold coin in Pune, max 5000", date(2026, 12, 28))
    assert card.item == "10 gram gold coin"
    llm = Fixed({**PHONE, "item": "gold coin", "shareable_facts": ["Weight 10 g"]})
    assert make_plan(llm, "a 10 gram gold coin", date(2026, 12, 28)).item == "10 gram gold coin"


def test_each_is_not_a_total(dubash, web):
    dubash.plans = [{**WHOLE, "quantity": 25, "max_price_rupees": 9000, "shareable_facts": []}]
    dubash.hear("25 chairs in Jaipur by 5 January, at most 9000 rupees each")
    assert dubash.state == "working"
    wait(dubash, web)


def test_an_answer_is_not_a_new_job(phones, web):
    """From a live try: "900 for one" about stools became a geyser."""
    phones.plans = [{**PHONE, "max_price_rupees": 10}]
    phones.hear("an iPhone in Jaipur for 10 rupees")
    phones.plans = [{**PHONE, "max_price_rupees": 75000}]
    reply_with(web, says("All right.", "job"))
    phones.hear("75000 for one")
    assert phones.state == "working" and any("10 rupees" in line for line in phones._said)
    wait(phones, web)


@pytest.mark.parametrize("words", ["iphone for ten rupees", "an iPhone under 10 rupees"])
def test_a_thing_and_a_price_are_enough(phones, web, words):
    phones.plans = [{**PHONE, "max_price_rupees": 10}]
    reply_with(web, says("I cannot buy that, but I can compare.", "talk"))
    phones.hear(words)
    assert phones.state == "asking" and phones.task is None


def test_a_story_with_a_price_is_only_talk(phones, web):
    reply_with(web, says("That was a good price.", "talk"))
    phones.hear("I sold my old phone for 500 rupees")
    assert phones.state == "idle" and phones.task is None


def test_a_limit_said_as_not_more(dubash, web):
    """From a live try: the answer "900 se zyada nahi" was asked for again."""
    dubash.plans = [{**WHOLE, "max_price_rupees": None, "shareable_facts": []}]
    dubash.hear("मुझे जयपुर में 5 January तक 25 कुर्सियाँ चाहिए")
    assert dubash.state == "asking"
    dubash.hear("900 se zyada nahi")
    assert dubash.state != "asking" or "900" in dubash.line.text
    if dubash.task:
        wait(dubash, web)


@pytest.mark.parametrize(
    ("words", "item", "quantity", "expected"),
    [
        ("मुझे 750 watt का mixer grinder चाहिए", "mixer grinder", 750, ("750 watt mixer grinder", 1)),
        ("a 750W mixer grinder", "mixer grinder", 750, ("750 watt mixer grinder", 1)),
        ("48 inch ceiling fans in Pune", "ceiling fans", 48, ("48 inch ceiling fans", None)),
        ("12 ceiling fans of 48 inch", "ceiling fans", 12, ("48 inch ceiling fans", 12)),
        ("5 kg rice", "rice", 5, ("kg of rice", 5)),
    ],
)
def test_a_size_is_not_a_number_of_pieces(words, item, quantity, expected):
    llm = Fixed({**PHONE, "item": item, "quantity": quantity, "shareable_facts": []})
    card = make_plan(llm, words, date(2026, 12, 28))
    assert (card.item, card.quantity) == expected
