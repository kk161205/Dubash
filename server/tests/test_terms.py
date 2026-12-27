"""What an offer includes: only the supplier's own words count, and the whole cost decides."""

import json

import pytest

from dubash.chat import claims_unknown_terms
from dubash.desk.offers import best_offers
from dubash.desk.terms import Needs, Terms, load_terms, only_what_was_said
from dubash.reporter.report import gather_facts, write_report

ALL = Terms("included", None, True, "included", None, None, 12, "Prestige")
NOTHING = Terms()


@pytest.mark.parametrize(
    ("words", "asked", "kept"),
    [
        ("₹620 each", set(), NOTHING),
        (
            "Yes, everything is included",
            {"gst", "delivery"},
            Terms(gst="included", delivery="included"),
        ),
        ("जीएसटी शामिल है", set(), Terms(gst="included")),
        ("एक साल की वारंटी है", set(), Terms(warranty_months=12)),
        # "It should be fine" is no answer.
        ("Shayad bill ho jayega", {"bill"}, NOTHING),
        ("बिल शायद मिल जाएगा", {"bill"}, NOTHING),
        (None, {"bill"}, NOTHING),
    ],
)
def test_a_term_needs_the_suppliers_words(words, asked, kept):
    assert only_what_was_said(ALL, words, asked) == kept


def test_an_amount_must_have_been_said():
    heard = Terms(gst="extra", gst_percent=12, delivery="extra", delivery_paise=50000)
    assert only_what_was_said(heard, "GST 12% extra, delivery alag", set()) == Terms(
        gst="extra", gst_percent=12, delivery="extra"
    )


def test_the_whole_cost_of_one_piece():
    assert Terms(gst="extra").all_in(50000, 10) == 59000
    assert Terms(gst="extra", delivery="extra", delivery_percent=5).all_in(50000, 10) == 61500
    assert Terms(gst="included", delivery="extra", delivery_paise=20000).all_in(50000, 10) == 52000


@pytest.fixture
def needs(db, task):
    def need(**values):
        db.execute("UPDATE tasks SET needs = ?", (json.dumps(values),))

    return need


ASKED = {"final": False, "original_words": "जी हाँ, 1 January तक"}
SETTLED = {"gst": "included", "delivery": "included"}


def test_gst_delivery_and_needs_come_before_the_bargain(db, new_talk, say_offer, needs):
    needs(bill=True, warranty_months=12)
    talk = new_talk("Supplier 1", terms=False)
    first = say_offer(talk, 600, **ASKED)
    assert first["move"] == "ASK_DETAILS"
    assert all(word in first["say"] for word in ("GST", "delivery", "bill", "warranty"))
    assert "जीएसटी" in first["say"]
    then = say_offer(
        talk,
        600,
        gst="included",
        delivery="included",
        gst_bill="yes",
        original_words="हाँ, सब शामिल है",
    )
    assert then["move"] == "ASK_LOWER"
    assert load_terms(db, talk) == Terms(gst="included", delivery="included", bill=True)
    # The warranty was left out, so it is asked for once more, after the bargain.
    last = say_offer(talk, 600, final=True, original_words="₹600 आख़िरी दाम है")
    assert last["move"] == "ASK_DETAILS" and "warranty" in last["say"] and "bill" not in last["say"]
    none = say_offer(talk, 600, original_words="वारंटी तो शायद")
    assert (
        none["move"] == "REPEAT_BACK" and "with GST, with delivery, with a GST bill" in none["say"]
    )


def make_offer(db, new_talk, confirmed_offer, name, price, **terms):
    talk = new_talk(name)
    db.execute(
        "UPDATE offer_terms SET terms = ? WHERE conversation_id = ?", (json.dumps(terms), talk)
    )
    confirmed_offer(talk, price)
    db.execute(
        "UPDATE conversations SET state = 'finished', outcome = 'offer' WHERE id = ?", (talk,)
    )


def test_the_lowest_total_wins_and_not_the_lowest_price(db, task, new_talk, confirmed_offer):
    offer = lambda *what, **terms: make_offer(db, new_talk, confirmed_offer, *what, **terms)  # noqa: E731
    offer("All in", 640, gst="included", delivery="included")
    offer("Sounds cheap", 570, gst="extra", delivery="extra", delivery_percent=4)
    best = best_offers(db, task)
    assert [one["all_in_paise"] for one in best] == [64000, 69540]
    english = write_report(gather_facts(db, task), "English")
    assert "All in: ₹640 each with GST and delivery" in english
    assert "Sounds cheap said ₹570, but with everything that is ₹695.40." in english


def test_a_missing_need_is_never_recommended(db, task, new_talk, confirmed_offer, needs):
    needs(bill=True)
    make_offer(db, new_talk, confirmed_offer, "No bill", 500, bill=False)
    make_offer(db, new_talk, confirmed_offer, "Quiet", 550)
    assert best_offers(db, task) == []
    english = write_report(gather_facts(db, task), "English")
    assert "Nobody could meet all your needs." in english
    assert "The closest is No bill at ₹500, but it gives no GST bill." in english
    make_offer(
        db, new_talk, confirmed_offer, "Proper", 650, bill=True, gst="included", delivery="included"
    )
    [best] = best_offers(db, task)
    assert best["price_paise"] == 65000
    hindi = write_report(gather_facts(db, task), "Hindi")
    assert "No bill का दाम ₹500 था, पर वे जीएसटी बिल नहीं देते।" in hindi


def test_near_prices_are_decided_by_what_comes_with_them(db, task, new_talk, confirmed_offer):
    make_offer(db, new_talk, confirmed_offer, "Bare", 640, gst="included", delivery="included")
    more = {"gst": "included", "delivery": "included", "warranty_months": 12}
    make_offer(db, new_talk, confirmed_offer, "More", 650, **more)
    assert best_offers(db, task)[0]["price_paise"] == 65000


def test_a_rival_must_include_as_much(db, new_talk, confirmed_offer, say_offer):
    make_offer(db, new_talk, confirmed_offer, "Extra", 500, gst="extra", delivery="included")
    assert say_offer(new_talk("Supplier 2"), 740, **ASKED)["move"] == "ASK_LOWER"
    make_offer(db, new_talk, confirmed_offer, "All in", 690, gst="included", delivery="included")
    told = say_offer(new_talk("Supplier 3"), 740, **ASKED)
    assert told["move"] == "MENTION_RIVAL" and "690" in told["say"]


OFFERS = [
    {
        "who": "Sharma Store",
        "terms": {"bill": True, "warranty_months": None, "gst": "included", "delivery": None},
    },
    {
        "who": "City Traders",
        "terms": {"bill": None, "warranty_months": 0, "gst": None, "delivery": None},
    },
]


@pytest.mark.parametrize(
    ("text", "wrong"),
    [
        ("Both can include a GST bill.", True),
        ("Sharma Store gives a GST bill.", False),
        ("City Traders gives a GST bill.", True),
        ("City Traders did not say if there is a GST bill.", False),
        ("City Traders देते हैं जीएसटी बिल।", True),
        ("It has a one-year warranty.", True),
        ("Do you need a warranty?", False),
        ("Sharma Store is the cheapest.", False),
    ],
)
def test_the_chat_cannot_invent_a_term(text, wrong):
    assert claims_unknown_terms(text, OFFERS) is wrong


def test_needs_in_words():
    assert Needs(bill=True, warranty_months=12).in_words() == [
        "a GST bill",
        "a warranty of 12 months",
    ]
