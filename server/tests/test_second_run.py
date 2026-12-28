"""Faults that a critic found in the second judged run of 28 December."""

import json

import pytest

from dubash.conversations.small_talk import only_what_is_true
from dubash.desk.offers import takes_the_day_back
from dubash.desk.prices import mark_small_prices, with_rupees


def saved(db, talk):
    return db.execute(
        "SELECT price_paise, delivery_date, confirmed FROM offers"
        " WHERE conversation_id = ? AND valid = 1",
        (talk,),
    ).fetchone()


@pytest.mark.parametrize(
    ("words", "sent", "price"),
    [
        ("मेरा आखिरी भाव 89 ही है", 89, 89),
        ("मेरा आखिरी भाव 89 ही है", 105, 89),
        ("93 में काम नहीं चलेगा। अपना order चाहिए तो 92 पर आ जाइए।", 92, 92),
        ("बानवे लगेगा।", 105, 92),
        ("मेरा बानवे ही आखिरी rate है, इससे नीचे कुछ possible नहीं है।", 0, 92),
        ("Ninety two is my last price.", 105, 92),
        ("ninety-two, final", 92, 92),
        ("₹89 last", 89, 89),
        # None of these names a price.
        ("नब्बे दिन की warranty है।", 90, 105),
        ("90 plates आज भेज सकता हूँ", 90, 105),
        ("90 से नीचे नहीं जाऊँगा, पर 98 ठीक है", 98, 98),
        ("GST 60 का नहीं लगता", 105, 105),
        ("हाँ, ठीक है।", 0, 105),
    ],
)
def test_a_new_price_under_100_counts(db, new_talk, say_offer, words, sent, price):
    talk = new_talk("City")
    say_offer(talk, 105, original_words="₹105 each, 50 by 30 December")
    say_offer(talk, sent, original_words=words)
    assert saved(db, talk)["price_paise"] == price * 100


def test_a_small_number_is_no_price_of_a_dear_thing():
    assert mark_small_prices("89 ही है", 5100) == "89 ही है"
    assert "₹" not in with_rupees("इससे नीचे एक रुपया नहीं हो सकता")
    assert "नहीं" in with_rupees("इससे नीचे एक रुपया नहीं हो सकता")


@pytest.mark.parametrize(
    "words",
    [
        "जी, 31 दिसंबर वाली बात गलत है। बाकी सब सही है।",
        "हाँ, बिल्कुल सही। पर ये 31 तारीख़ तक भेजना मुश्किल है।",
        "Yes, correct. But by the 31st is difficult.",
        "हाँ सही है, पर तब तक नहीं हो पाएगा।",
    ],
)
def test_a_yes_that_takes_the_day_back_is_no_yes(db, new_talk, say_offer, words):
    talk = new_talk("City")
    said = "600 is my last price, 50 by 31 December"
    first = say_offer(talk, 600, delivery_date="2026-12-31", final=True, original_words=said)
    assert first["move"] == "REPEAT_BACK"
    reply = say_offer(talk, 600, delivery_date="2026-12-31", confirmed=True, original_words=words)
    now = saved(db, talk)
    assert not now["confirmed"] and now["delivery_date"] is None
    assert reply["move"] == "ASK_MISSING"
    say_offer(talk, 0, original_words="2 January तक भेज दूँगा")
    assert saved(db, talk)["delivery_date"] == "2027-01-02"


@pytest.mark.parametrize(
    "words",
    [
        "हाँ, सही है। इससे कम नहीं होगा।",
        "हाँ, 31 दिसंबर तक, कोई मुश्किल नहीं।",
        "हाँ, 31 दिसंबर तक पहुँचा दूँगा, उससे पहले नहीं हो पाएगा।",
        "600 तक नहीं आ सकता",
        "Yes, by 31 December, no problem.",
        "GST bill नहीं दे सकते।",
        "हाँ सही है। अभी तक कोई दिक्कत नहीं हुई।",
    ],
)
def test_these_keep_the_day(words):
    assert not takes_the_day_back(words)


@pytest.mark.parametrize(
    ("words", "sent", "day"),
    [
        ("Delivery costs 4% on top of the price. बाकी कल बात करेंगे।", "2026-12-26", "2026-12-30"),
        ("आज ही phone से part भेजो, तो दो सौ दस पे मानूँगा।", "2026-12-25", "2026-12-30"),
        ("Send me the money tomorrow.", "2026-12-26", "2026-12-30"),
        ("Tell me by tomorrow evening.", "2026-12-26", "2026-12-30"),
        ("कल तक order दे दो", "2026-12-26", "2026-12-30"),
        ("Stock is only till tomorrow.", "2026-12-26", "2026-12-30"),
        ("कल payment कर दो, 31 December तक माल पहुँचा दूँगा।", "2026-12-31", "2026-12-31"),
        ("31 December तक पक्का कर दूँगा", "2026-12-31", "2026-12-31"),
        ("कल भेज दूँगा", "", "2026-12-26"),
    ],
)
def test_only_words_about_the_goods_change_the_day(db, new_talk, say_offer, words, sent, day):
    talk = new_talk("City")
    said = "₹245, all 50 by 30 December"
    say_offer(talk, 245, delivery_date="2026-12-30", original_words=said)
    say_offer(talk, 0, delivery_date=sent, original_words=words)
    assert saved(db, talk)["delivery_date"] == day


def test_not_one_rupee_less_is_no_price(db, new_talk, say_offer):
    talk = new_talk("City")
    say_offer(talk, 5100, original_words="₹5100 लगेगा। 50 by 1 January.")
    words = "पाँच हज़ार एक सौ मेरा final भाव है, इससे नीचे एक रुपया नहीं हो सकता।"
    reply = say_offer(talk, 1, final=True, original_words=words)
    assert reply["move"] == "REPEAT_BACK" and saved(db, talk)["price_paise"] == 510000
    again = new_talk("Verma")
    say_offer(again, 5350, original_words="fifty three fifty. 50 by 1 January.")
    reply = say_offer(again, 535, original_words="I told you the fair price: fifty three fifty.")
    assert "535 " not in json.dumps(reply) and saved(db, again)["price_paise"] == 535000


@pytest.mark.parametrize(
    ("text", "heard", "expected"),
    [
        (
            "I am sorry, I do not have the answer to that. What is your last price?",
            "Which shop is that? I stay at thirty fifty.",
            "I cannot tell you the name of the shop. What is your last price?",
        ),
        (
            "जी, मैं यह बात Asha जी से पूछ लूँगी। आपका आखिरी दाम क्या है?",
            "मुझे नहीं लगता। वो कौन सी दुकान है?",
            "जी, दुकान का नाम तो मैं नहीं बता सकती। आपका आखिरी दाम क्या है?",
        ),
    ],
)
def test_which_shop_gets_a_plain_answer(text, heard, expected):
    said = only_what_is_true(text, heard, "Asha", "", others=False, rival_told=True)
    assert said == expected
