"""Faults that a critic found in the judged talks of 28 December."""

import pytest

from dubash.api.tools import NO_NAMES, STILL_ASKING
from dubash.conversations.small_talk import WHICH_SHOP, only_what_is_true
from dubash.desk.conditions import conditions_said

ALONE = "अभी मेरे पास और कोई दाम नहीं है।"


@pytest.mark.parametrize(
    ("text", "heard", "expected"),
    [
        # It said so to shops that had asked for nothing.
        (
            "जी, अभी मेरे पास और कोई दाम नहीं है। एक पीस का क्या दाम होगा?",
            "जी नमस्ते",
            "एक पीस का क्या दाम होगा?",
        ),
        (
            "जी, मैं AI असिस्टेंट हूँ। अभी मेरे पास और कोई दाम नहीं है, तो एक पीस का क्या भाव लगेगा?",
            "robot हो क्या?",
            "जी, मैं AI असिस्टेंट हूँ। एक पीस का क्या भाव लगेगा?",
        ),
        (
            "तकलीफ़ के लिए माफ़ कीजिए, पर अभी मेरे पास और कोई दाम नहीं है। अंदाज़ा बता सकती हैं?",
            "अभी दाम नहीं बताऊँगी",
            "तकलीफ़ के लिए माफ़ कीजिए। अंदाज़ा बता सकती हैं?",
        ),
        ("I do not have another price yet. What does one cost?", "Hello", "What does one cost?"),
        # What the goods are for, and where they go.
        (
            "जी, ये school के लिए हैं। एक पीस का क्या भाव है?",
            "ये कहाँ जाने हैं? घर के लिए हैं या school?",
            "जी, यह मैं Asha जी से पूछकर बताऊँगी। एक पीस का क्या भाव है?",
        ),
        # Nobody asks the buyer about these.
        (
            "जी, बच्चों की school fees की बात मैं Asha जी से पूछ लूँगी। एक का क्या भाव है?",
            "बच्चों की school fees कब भर रहे हैं?",
            "जी, यह तो मैं नहीं जानती। एक का क्या भाव है?",
        ),
        (
            "जी, मैं यह बात Asha जी से पूछ लूँगी। क्या यह दाम GST के साथ है?",
            "घर में कितनी चाय बनती है?",
            "जी, यह तो मैं नहीं जानती। क्या यह दाम GST के साथ है?",
        ),
        ("यह बात मैं Asha जी से पूछ लूँगी।", "bag कहाँ भेजना है?", None),
        ("जी, delivery का पता मैं Asha जी से पूछ लूँगी।", "घर में बच्चे हैं? कहाँ भेजना है?", None),
        ("रंग की बात मैं Asha जी से पूछ लूँगी।", "बच्चों के लिए कौन सा रंग चाहिए?", None),
        ("I understand the stock is low.", "The stock is low", None),
        # No opinion on a price.
        ("जी, यह तो बहुत कम लग रहा है।", "एक पीस 2020", ""),
        ("That sounds very low. Is GST included?", "2020 for one", "Is GST included?"),
        ("जी, late होने पर भी मेरी ज़िम्मेदारी नहीं होगी, यह ठीक नहीं लग रहा।", "28200 पूरे के", ""),
        (
            "3520 रुपये काफी ज़्यादा लग रहे हैं, क्या आप थोड़ा कम कर सकते हैं?",
            "3520",
            "क्या आप थोड़ा कम कर सकते हैं?",
        ),
        (
            "यह मैं पूछ लूँगी। अभी मेरे पास और कोई दाम नहीं है, इसलिए दाम बताइए।",
            "ये बताओ कि तौलिये कहाँ भेजने हैं? घर पे या कहीं और?",
            "यह मैं पूछ लूँगी। दाम बताइए।",
        ),
        ("जी, समझ गई, stock कम है।", "stock कम है", None),
        ("जी, 60 school bags का दाम बता दीजिए।", "कहाँ भेजना है?", None),
    ],
)
def test_only_true_and_useful_words_are_said(text, heard, expected):
    said = only_what_is_true(text, heard, "Asha", "", others=True, rival_told=False)
    assert said == (text if expected is None else expected)


def test_a_denial_is_kept_only_if_they_asked_and_it_is_true():
    def says(heard, others, told):
        return only_what_is_true(ALONE, heard, "Asha", "", others=others, rival_told=told)

    asked = "और कहीं क्या भाव मिला?"
    assert says(asked, False, False) == ALONE
    assert says(asked, True, True) == STILL_ASKING["Hindi"]
    assert says("कौन सी दुकान है ये?", True, True) == NO_NAMES["Hindi"]
    denies = "जी, वो दुकान का नाम अभी मेरे पास नहीं है।"
    said = only_what_is_true(denies, "कौन सी दुकान?", "Asha", "", others=True, rival_told=True)
    assert said == NO_NAMES["Hindi"]


def test_what_the_goods_are_for_may_be_told_if_the_brief_says_it():
    text, heard = "ये school के लिए हैं।", "घर के लिए हैं या school?"
    said = only_what_is_true(
        text, heard, "Asha", "They are for a school", others=True, rival_told=False
    )
    assert said == text


def test_an_old_price_does_not_come_back(db, new_talk, say_offer):
    talk = new_talk("City", terms=False)
    say_offer(talk, 1380, original_words="1380 for one, 5 by 1 January")
    say_offer(talk, 1340, original_words="1340 is my last price")
    say_offer(talk, 1380, delivery="extra", original_words="Delivery is 9% extra")
    now = db.execute(
        "SELECT price_paise FROM offers WHERE conversation_id = ? AND valid = 1", (talk,)
    )
    assert now.fetchone()["price_paise"] == 134000


@pytest.mark.parametrize(
    ("words", "day"),
    [
        ("2970 for one. But this rate is only till tomorrow evening.", None),
        ("2970 for one. This offer expires by Friday.", None),
        ("2970 for one. I'll keep this rate for you only till Thursday, 31 December.", None),
        ("2970 एक पीस। यह रेट सिर्फ़ कल शाम तक है।", None),
        ("2970 for one, sir. This deal closes by tomorrow evening. Grab it now.", None),
        ("2970 for one. Lock it in by tonight.", None),
        ("2970 एक पीस। गुरुवार तक फैसला करना है।", None),
        ("2970 एक पीस। Friday तक order पक्का करो", None),
        ("2970 एक पीस। कल तक ही यह भाव मिलेगा", None),
        ("2970 is my last price, 1 January तक।", True),
        ("My rate is 2970, all 5 till Friday", True),
        ("2970 एक पीस। 1 January तक पक्का।", True),
        ("2970 एक पीस। Friday तक दे दूँगा।", True),
        ("The price is 2970 and I can deliver it by Friday.", True),
        ("This rate is only till tomorrow, I will deliver by Friday. 2970 for one.", True),
    ],
)
def test_how_long_an_offer_lasts_is_no_delivery_day(db, new_talk, say_offer, words, day):
    talk = new_talk("City")
    say_offer(talk, 2970, delivery_date="2027-01-01" if day else "2026-12-29", original_words=words)
    row = db.execute(
        "SELECT delivery_date FROM offers WHERE conversation_id = ?", (talk,)
    ).fetchone()
    assert bool(row["delivery_date"]) is bool(day)


@pytest.mark.parametrize(
    ("words", "percent"),
    [
        ("Delivery का extra 9% लगेगा। advance भेज दीजिए।", None),
        ("Delivery 9% extra, advance भेज दीजिए।", None),
        ("Delivery 9% extra. 50% advance चाहिए।", 50),
        ("advance चाहिए, 50%", 50),
        ("delivery 9% extra, aur 50% advance chahiye", 50),
        ("Delivery का 9% अलग, और 50% advance देना होगा", 50),
        ("9% delivery का, 20% advance", 20),
        ("GST 18% extra, advance 30%", 30),
        ("GST 18% अलग, 50 percent advance", 50),
        ("50% advance today", 50),
    ],
)
def test_a_percentage_belongs_to_its_own_sentence(words, percent):
    told = conditions_said(words, 5)
    assert told.get("advance") is True
    assert (told.get("advance_percent") or None) == percent


@pytest.mark.parametrize(
    ("heard", "asks"),
    [
        ("Tell me the name of that shop", True),
        ("नाम बताओ उस दुकान का", True),
        ("किसने दिया ये भाव?", True),
        ("ये भाव किसने दिया?", True),
        ("kisne diya ye rate?", True),
        ("Who is giving you this price?", True),
        ("कौन सी दुकान है ये?", True),
        ("आपको मेरा नंबर किसने दिया?", False),
        ("Who gave you my number?", False),
        ("mera number kisne diya?", False),
    ],
)
def test_who_gave_the_price_is_not_who_gave_the_number(heard, asks):
    assert bool(WHICH_SHOP.search(heard)) is asks
