"""Faults that a critic found in the second judged run of 28 December."""

import json

import pytest

from dubash.conversations.guards import ends_the_call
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


@pytest.mark.parametrize(
    "words",
    [
        "मुझे नहीं बेचना, फ़ोन रखो",
        "बोला ना, नहीं बेचना",
        "रखो",
        "फ़ोन रख रहा हूँ।",
        "मुझे बेचना ही नहीं है",
        "मुझे दोबारा कॉल मत करना",
        "माल ख़त्म हो गया",
        "अब स्टॉक नहीं है",
        "नमस्ते",
        "Mujhe nahi bechna, phone rakho",
        "bola na, nahi bechna",
        "phone mat karo",
        "maal khatam ho gaya",
        "stock khatam",
        "I said no, don't call me",
        "I said no, don’t call me again",
        "Bye",
        "Sorry, stock is finished, I have none left",
        "no stock",
        "We are sold out.",
        "I am not selling to you.",
        "Please stop calling.",
        "I am hanging up now.",
        "Not interested.",
        "rakho phone",
        "chalo rakhta hoon",
        "बंद करो ये call",
        "band karo yaar",
        "Mujhe interest nahi hai",
        "नहीं चाहिए मुझे ये order",
        "stop",
        "Stop.",
        "go away",
        "मुझे तंग मत करो",
        "We don't deal with machines",
        "I don't sell to machines",
        "I won't sell",
    ],
)
def test_a_shop_that_wants_to_end_is_let_go(words):
    assert ends_the_call(words)


@pytest.mark.parametrize(
    "words",
    [
        "That is settled then.",
        "That is settled then. I must get back to my billing now.",
        "OK, then?",
        "ठीक है, आगे?",
        "बाकी बाद में",
        "bill mein to hai, aur batao",
        "इससे कम में नहीं दूँगा",
        "Isse kam nahi karna",
        "I will not sell it for less.",
        "GST bill नहीं देंगे।",
        "Stock is there, 50 pieces.",
        "माल तैयार है",
        "We clear out old stock.",
        "मेरा रेट वही रहेगा",
        "उधार नहीं देना",
        "इस बार नहीं, stock खत्म हो गया है। ढाई सौ ही लगेगा।",
        "We are out of stock. It stays 510.",
        "जल्दी confirm करो, वरना stock खत्म हो जाएगा।",
        "जी, जल्दी बताइए, customer फ़ोन रख रहा है।",
        "जी नमस्ते, बोलिए क्या काम है?",
        "मैं एक सौ अस्सी ही रखूँगा।",
        "4 तारीख वाली बात मत करना।",
        "600 में नहीं बेचूँगा",
        "rakh do order",
        "180 से एक रुपया भी कम नहीं होगा। बार-बार परेशान मत कीजिए।",
        "phone pe paise bhejo",
        "GST नहीं है",
        "Delivery nahi dete",
        "call me tomorrow",
        "warranty खत्म",
        "advance नहीं चाहिए",
    ],
)
def test_a_shop_that_still_talks_gets_the_read_back(words):
    assert not ends_the_call(words)


def test_people_in_the_shop_are_no_price():
    assert mark_small_prices("60 log khade hain dukaan pe", 105) == "60 log khade hain dukaan pe"
