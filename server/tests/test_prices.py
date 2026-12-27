"""Prices the way people say them. Most have no "rupees", and many have no digits."""

import re

import pytest

from dubash.conversations.text import HUMAN_CLAIM
from dubash.desk.offers import prices_given
from dubash.desk.prices import charges, how_many, with_rupees
from dubash.numbers import with_digits
from dubash.suppliers.spoken import in_english_words, in_hindi_words


def found(words: str) -> list[float]:
    return [float(one.replace(",", "")) for one in re.findall(r"₹([\d,.]*\d)", words)]


@pytest.mark.parametrize(
    ("words", "price"),
    [
        ("chalo 760", 760),
        ("760 lagega", 760),
        ("seven sixty", 760),
        ("saat sau saath", 760),
        ("saat sau saath mein gst", 700),
        ("सात सौ साठ", 760),
        ("saadhe saat sau", 750),
        ("dhai sau", 250),
        ("पौने आठ सौ", 775),
        ("dedh hazaar", 1500),
        ("twelve fifty", 1250),
        ("7.5 hundred", 750),
        ("1.2k", 1200),
        ("750/-", 750),
        ("₹७५०", 750),
        ("sahashe chalis shevat", 640),
        ("सहाशे चाळीस", 640),
        ("575 le lo beta", 575),
        ("45 lagega", 45),
        ("84.50", 84.5),
        ("590 plus gst plus 600 tempo", 590),
        ("640 ek ka. par 50 nahi hai, 35 padi hai", 640),
        ("haan 4 tak. 630 wala", 630),
        ("₹760, 50 पीस 29 तक", 760),
        ("50 pieces by 29 December", None),
        ("transport ka 600 alag", None),
        ("12 percent gst", None),
        ("I can come at 4 on Sunday", None),
    ],
)
def test_a_price_is_found_as_people_say_it(words, price):
    assert found(with_rupees(words, 50)) == ([price] if price else [])


@pytest.mark.parametrize(
    ("words", "price"),
    [
        ("chhe sau pachaas. matlab 650. nahi nahi 630, galat bol diya", 630),
        ("nahi 480 fix hai", 480),
        ("nahi, 590 last", 590),
        ("nahi 600 mein nahi hoga", None),
        ("650?", None),
    ],
)
def test_a_no_and_a_correction(words, price):
    assert prices_given(words) == ({price * 100} if price else set())


def test_spoken_prices_are_read_back():
    for number in [*range(100, 1000, 5), *range(1000, 9999, 50)]:
        assert with_digits(in_hindi_words(number)) == str(number), in_hindi_words(number)
        assert with_digits(in_english_words(number)) == str(number), in_english_words(number)


def test_a_good_deal_without_the_word_rupees_is_kept(db, new_talk, say_offer):
    """From a talk with a person: the agent sent one piece, and Dubash walked away."""
    talk = new_talk("Shop")
    first = say_offer(talk, 580, quantity=1, original_words="580 ka hai, 1 January tak")
    assert first["move"] == "ASK_LOWER"
    say_offer(talk, 575, quantity=1, original_words="575 le lo beta, tumhare liye")
    row = db.execute("SELECT price_paise, quantity FROM offers WHERE valid = 1").fetchone()
    assert tuple(row) == (57500, None)


def test_a_price_that_code_cannot_read_is_asked_and_not_saved(db, new_talk, say_offer):
    talk = new_talk("Shop")
    unread = {"original_words": "ಆರು ನೂರ ನಲವತ್ತು", "quantity": 0, "delivery_date": ""}
    asked = say_offer(talk, 400, **unread)
    assert "misheard" in asked["say"] and "400 rupees" in asked["say"]
    assert db.execute("SELECT COUNT(*) FROM offers").fetchone()[0] == 0
    say_offer(talk, 640, original_words="nahi, 640")
    assert db.execute("SELECT price_paise FROM offers").fetchone()[0] == 64000


def test_the_tempo_and_the_tax_count(db, new_talk, say_offer):
    db.execute("UPDATE tasks SET max_price_paise = 70000, quantity = 50")
    talk = new_talk("Shop", terms=False)
    say_offer(talk, 590, original_words="590 plus GST plus 600 tempo, 1 January tak")
    last = {"original_words": "590 last price", "final": True}
    assert say_offer(talk, 590, **last)["move"] == "REPEAT_BACK"
    assert say_offer(talk, 590, confirmed=True, original_words="haan sahi hai")["move"] == "DECLINE"


@pytest.mark.parametrize(
    ("words", "human"),
    [
        ("जी, मैं अकेली ही हूँ, शादी नहीं हुई।", True),
        ("जी, मैं एक serious buyer हूँ।", True),
        ("I am a serious buyer.", True),
        ("Yes, I have eaten.", True),
        ("मैं AI असिस्टेंट हूँ, मैं इंसान नहीं हूँ।", False),
        ("I am an AI, not a person, so I don't eat.", False),
        ("Asha जी serious buyer हैं।", False),
    ],
)
def test_dubash_never_acts_as_a_person(words, human):
    assert bool(HUMAN_CLAIM.search(words)) is human


@pytest.mark.parametrize(
    ("words", "read", "count"),
    [
        ("मुझे जयपुर में 5 जनवरी तक 20 स्टील की बोतलें चाहिए\nUser: पता नहीं", 5, 20),
        ("20 steel bottles by 5 January, at most 400 rupees each", 5, 20),
        ("5 bottles by 5 January", 5, 5),
        ("steel bottles by January 5", 5, None),
        ("a dozen bottles by 5 January", 12, 12),
    ],
)
def test_the_day_of_a_date_is_not_how_many(words, read, count):
    assert how_many(words, read) == count


@pytest.mark.parametrize(
    ("words", "extra"),
    [
        ("डिलीवरी 20 बैग की शनिवार को", []),
        ("20 पीस की डिलीवरी 2 January तक हो जाएगी", []),
        ("₹510, delivery 200 extra", [200]),
    ],
)
def test_pieces_and_days_are_no_charge(words, extra):
    """From a practice job: "₹20 extra for delivery" was read back, and nobody had said it."""
    assert charges(with_digits(words)) == extra


def test_thousands_with_a_rest():
    assert prices_given("2 हज़ार 50 लगेगा") == {205000}
    assert with_digits("2 thousand 50 pieces") == "2000 50 pieces"
