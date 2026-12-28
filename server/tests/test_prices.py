"""Prices the way people say them. Most have no "rupees", and many have no digits."""

import re
from datetime import date

import pytest

from dubash.conversations.guards import safe_reaction
from dubash.conversations.store import language_in_talk, language_of
from dubash.conversations.text import HUMAN_CLAIM
from dubash.desk.offers import loses_patience, prices_given
from dubash.desk.prices import charges, how_many, with_rupees
from dubash.numbers import with_digits
from dubash.suppliers.spoken import in_english_words, in_hindi_words

NEEDED_BY = "2027-01-01"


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
        ("Asha जी serious buyer हैं।", True),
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


@pytest.mark.parametrize(
    ("words", "price"),
    [
        ("sister price is good only, others sell 550", None),
        ("market mein 550 hai, main 480 dunga", 48000),
        ("The market price is 550 but I will give it for 480", 48000),
        ("मुझे खुद 500 का पड़ता है, 560 दे दूँगा", 56000),
        ("pehle 600 tha, ab 560 hai", 56000),
        ("मैंने 480 बोला था", 48000),
        ("I already told you, 480", 48000),
        ("दूसरी दुकान 600 लेती है", None),
        ("चारशे साठ शेवटचे", 46000),
    ],
)
def test_only_the_shops_own_price_counts(words, price):
    """From a live try: "others sell 550" was saved, after an offer of 480."""
    assert prices_given(words) == ({price} if price else set())


def test_another_shops_price_changes_nothing(new_talk, say_offer):
    talk = new_talk("Supplier 1")
    say_offer(talk, 480, original_words="480 for one")
    reply = say_offer(talk, 550, original_words="sister price is good only, others sell 550")
    assert "520" not in reply["say"] and "500" not in reply["say"]


@pytest.mark.parametrize(
    "words", ["Do not waste my time.", "Lena hai toh bolo", "I already told you"]
)
def test_a_shop_in_a_hurry_is_asked_once_more(new_talk, say_offer, words):
    talk = new_talk("Supplier 1")
    first = say_offer(talk, 545, original_words=f"545 for one. {words}")
    assert first["move"] == "ASK_LOWER" and "very last price" in first["say"]
    then = say_offer(talk, 545, original_words="No, 545")
    assert then["move"] != "ASK_LOWER"


def test_a_crowd_in_the_shop_is_only_small_talk():
    """From practice runs: 11 of 24 shops were asked for less only once, because of such words."""
    for words in (
        "नमस्ते जी, बताइए। आजकल दुकान पर बहुत भीड़ है",
        "अभी थोड़ा busy हूँ, जल्दी बताइए",
        "last season के stock हैं, जल्दी निकालने हैं",
    ):
        assert not loses_patience(words)
        assert not loses_patience(words, asked_for_less=True)
    assert not loses_patience("यह जल्दी ख़राब नहीं होता", asked_for_less=True)
    assert loses_patience("नहीं होगा, दुकान में भीड़ है", asked_for_less=True)
    assert loses_patience("480 ही, मैं busy हूँ", asked_for_less=True, stays=True)
    assert loses_patience("रेट फिक्स है") and loses_patience("How many times will you ask?")


def test_quick_delivery_is_no_hurry():
    assert not loses_patience("जल्दी डिलीवरी कर दूँगा")
    assert not loses_patience("I will send it quickly")


@pytest.mark.parametrize(
    ("words", "day"),
    [
        ("480, delivery khud le jao", None),
        ("480, delivery extra lagegi", None),
        ("480, delivery free hai", None),
        ("480, I will deliver by then", NEEDED_BY),
        ("480, डिलीवरी हो जाएगी", NEEDED_BY),
        ("480, उद्या मिळेल", "2026-12-28"),
    ],
)
def test_a_day_that_nobody_said_is_not_saved(db, new_talk, say_offer, words, day, monkeypatch):
    """From a live try: "take the delivery yourself" was saved with the user's own last day."""
    monkeypatch.setattr("dubash.desk.offers.india_today", lambda: date(2026, 12, 27))
    say_offer(new_talk("Supplier 1"), 480, original_words=words)
    assert db.execute("SELECT delivery_date FROM offers").fetchone()[0] == day


@pytest.mark.parametrize("words", ["That sounds reasonable.", "Asha जी गंभीर हैं।", "अच्छा दाम है।"])
def test_a_reaction_neither_praises_nor_knows_the_buyer(words):
    assert safe_reaction(words, language_of(words)) is None


def test_plastic_is_not_a_last_price(new_talk, say_offer):
    """ "प्लास्टिक" holds the word "लास्ट", so plastic chairs were never bargained for."""
    words = "प्लास्टिक chair का rate 730 है।"
    assert say_offer(new_talk("Supplier 1"), 730, original_words=words)["move"] == "ASK_LOWER"
    final = say_offer(new_talk("Supplier 2"), 730, original_words="730 लास्ट है")
    assert final["move"] != "ASK_LOWER"


def test_code_is_never_spoken():
    said = "That is a big order.</arg_value> <arg_key>reaction_en</arg_key> <arg_value>That is"
    assert safe_reaction(said, "English") == "That is a big order."


def test_certainly_is_no_total(new_talk, say_offer):
    """ "बिल्कुल" holds the word "कुल"."""
    reply = say_offer(new_talk("Supplier 1"), 480, original_words="बिल्कुल, ₹480 में दे दूँगा")
    assert reply["move"] == "ASK_LOWER"


@pytest.mark.parametrize(
    ("words", "marked"),
    [
        ("395 मेरा last price है, इससे नीचे एक rupee भी possible नहीं है।", ["395"]),
        ("40 का order 2 January तक पहुँच जाएगा।", []),
        ("40 का rate तीन सौ अस्सी लगेगा।", ["380"]),
    ],
)
def test_one_rupee_less_and_the_pieces_are_no_prices(words, marked):
    assert re.findall(r"₹([\d,]+)", with_rupees(words, 40)) == marked


@pytest.mark.parametrize(
    ("words", "language"),
    [
        ("GST alag, delivery bhi alag, 3 percent", "Hindi"),
        ("500 lagega", "Hindi"),
        ("rate fixed hai", "Hindi"),
        ("My main price is 500", "English"),
        ("No, 640 final", "English"),
    ],
)
def test_hindi_in_english_letters_is_hindi(words, language):
    assert language_of(words) == language


def test_a_few_words_keep_the_language_of_the_talk():
    assert language_in_talk("495 final", ["Kitna chahiye bhai?"]) == "Hindi"
    assert language_in_talk("495 final", ["Tell me what you need."]) == "English"
    assert language_in_talk("Yes, 495 is final", ["Kitna chahiye bhai?"]) == "English"
