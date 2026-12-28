"""Prices with a string attached. The critic played these shops by hand on 28 December."""

import json
from datetime import date

import pytest

from dubash.api.tools import ASKS_BUDGET, ASKS_PAYMENT, ASKS_TO_COME
from dubash.conversations.guards import PROMISES_ITSELF, WANTS_PERSON, safe_reaction
from dubash.conversations.store import language_of
from dubash.desk.conditions import conditions_said
from dubash.desk.offers import best_offers
from dubash.desk.terms import Terms, only_what_was_said
from dubash.dozens import one_of_a_dozen
from dubash.planner.days import day_named, day_relative
from dubash.reporter.report import gather_facts, write_report

TODAY = date(2026, 12, 28)


@pytest.mark.parametrize(
    ("words", "paise"),
    [
        ("ek dozen 5160 last, 2 dozen lo", 43000),
        ("chairs dozen ke hisaab se dete hain, ek dozen ka 5400", 45000),
        ("एक दर्जन 5400", 45000),
        ("5400 per dozen", 45000),
        ("2 dozen ka 10320", 43000),
        ("5160 ka ek dozen", 43000),
        ("430 each, 2 dozen lo", None),
        ("2 dozen, 430 each", None),
        ("430 में दे दूँगा", None),
    ],
)
def test_the_price_of_one_from_a_dozen(words, paise):
    assert one_of_a_dozen(words) == paise


def test_a_price_for_a_dozen_is_never_the_price_of_one(db, new_talk, say_offer):
    talk = new_talk("Dozen shop")
    say_offer(talk, 5400, original_words="ek dozen ka 5400, 1 January tak")
    price = "SELECT price_paise FROM offers WHERE valid = 1"
    assert db.execute(price).fetchone()[0] == 45000
    # The next price is by the dozen too, although nobody says it again.
    say_offer(
        talk,
        5160,
        original_words="achha 5160 last",
        earlier_words=["ek dozen ka 5400, 1 January tak"],
    )
    assert db.execute(price).fetchone()[0] == 43000


@pytest.mark.parametrize(
    ("words", "condition"),
    [
        ("440 only with 50% advance today, else 500", "50% paid in advance today"),
        ("yes with fifty percent advance", "50% paid in advance"),
        ("Yes, only if you pay today", "the payment made today"),
        ("आज पेमेंट करो तो 430", "the payment made today"),
        ("5000 advance dena padega", "5000 rupees paid in advance"),
        ("पूरा पेमेंट पहले", "the full amount paid in advance"),
        ("कैश में 430", "payment in cash"),
        ("cash doge to 430, online 450", "payment in cash"),
        ("410 UPI se abhi, warna 430", "the payment made today"),
        ("430, aur agar UPI se abhi karo to 410", "the payment made today"),
        ("abhi online kar do to 420", "the payment made today"),
        ("UPI bhi chalta hai", ""),
        ("GPay kar dena delivery pe", ""),
        ("kam se kam 2 dozen lena padega", "a minimum order of 24"),
        ("24 se kam nahi bechte", "a minimum order of 24"),
        ("sirf dozen mein milta hai", "a minimum order of 24"),
        ("440 last if advance is paid today, else 500", "part of the money paid in advance today"),
        ("440 last if advance is paid, else 500", "part of the money paid in advance"),
        ("dozen se kam nahi bechte, 24 lena padega", "a minimum order of 24"),
        ("you have to take 24", "a minimum order of 24"),
        ("advance nahi chahiye", ""),
        ("thank you in advance", ""),
        ("tell me in advance", ""),
        ("kam se kam 460 ek chair ka lagega", ""),
        ("430 se kam nahi hoga ek piece ka", ""),
        ("कम से कम 460 एक कुर्सी का लगेगा", ""),
        ("will you pay today?", ""),
        ("today's price is 440", ""),
        ("430 se kam nahi hoga", ""),
        ("We don't go below 430 for this order", ""),
        ("at least 430 lagega", ""),
        ("minimum order 10 pieces", ""),
    ],
)
def test_the_condition_of_a_price(words, condition):
    assert Terms(**conditions_said(words, 20)).condition() == condition


def test_a_condition_is_read_back_and_the_user_sees_it(db, task, new_talk, say_offer):
    talk = new_talk("City")
    first = "440 only with 50% advance today, else 500. 1 January tak, last price"
    reply = say_offer(talk, 440, original_words=first, final=True)
    assert reply["move"] == "REPEAT_BACK" and "50% paid in advance today" in reply["say"]
    assert say_offer(talk, 440, confirmed=True, original_words="Yes, right.")["move"] == "HOLD"
    db.execute("UPDATE conversations SET state = 'finished', outcome = 'offer'")
    facts = gather_facts(db, task)
    assert "This price needs 50% paid in advance today." in write_report(facts, "English")
    assert "आज ही 50% एडवांस देने पर" in write_report(facts, "Hindi")


@pytest.mark.parametrize(
    "answer",
    ["Yes, but with 50% advance", "हाँ, पर 500 सीढ़ी का मत भूलना", "हाँ, 200 तो लेबर का लगेगा"],
)
def test_a_yes_with_a_new_cost_is_read_back_again(db, new_talk, say_offer, answer):
    talk = new_talk("City")
    first = say_offer(talk, 430, original_words="430 last price, 1 January tak", final=True)
    assert first["move"] == "REPEAT_BACK"
    again = say_offer(talk, 430, confirmed=True, original_words=answer)
    assert again["move"] == "REPEAT_BACK"
    offer = db.execute("SELECT * FROM offers WHERE valid = 1").fetchone()
    assert (offer["price_paise"], offer["confirmed"]) == (43000, 0)
    assert say_offer(talk, 430, confirmed=True, original_words="Yes, right.")["move"] == "HOLD"


def test_a_shop_that_sells_only_more_is_asked_once(db, task, new_talk, say_offer):
    talk = new_talk("Bulk")
    words = "430 each last price, 1 January tak, minimum order 60 pieces"
    reply = say_offer(talk, 430, original_words=words, final=True)
    assert reply["move"] == "ASK_TERMS"
    assert say_offer(talk, 430, original_words="Nahi, itna kam nahi")["move"] == "DECLINE"
    assert not best_offers(db, task)


def test_the_shop_may_still_take_the_small_order(new_talk, say_offer):
    talk = new_talk("Bulk")
    words = "430 each last price, 1 January tak, minimum order 60 pieces"
    say_offer(talk, 430, original_words=words, final=True)
    assert say_offer(talk, 430, original_words="Theek hai, de denge")["move"] == "REPEAT_BACK"


def test_no_gst_on_top_without_a_bill(db, new_talk, say_offer):
    talk = new_talk("Local", terms=False)
    say_offer(
        talk,
        370,
        original_words="370, 1 January tak. लोकल पर GST बिल नहीं मिलेगा",
        gst="extra",
        bill=False,
    )
    terms = json.loads(db.execute("SELECT terms FROM offer_terms").fetchone()[0])
    assert (terms["gst"], terms["bill"]) == ("none", False)


@pytest.mark.parametrize(
    ("words", "day"),
    [
        ("2 tareekh tak", date(2027, 1, 2)),
        ("दो तारीख तक", date(2027, 1, 2)),
        ("30 tareekh", date(2026, 12, 30)),
        ("by the 2nd", date(2027, 1, 2)),
        ("on the 2nd floor", None),
        ("5 January", date(2027, 1, 5)),
        ("2 din mein", None),
    ],
)
def test_a_day_without_a_month_is_the_next_one(words, day):
    assert day_named(words, TODAY) == day


def test_an_ai_does_not_promise_to_come_or_pay():
    assert safe_reaction("जी, शाम को आ जाऊँगी", "Hindi") is None
    assert safe_reaction("Sure, I will come in the evening", "English") is None
    assert PROMISES_ITSELF.search("मैं आज ही पेमेंट कर दूँगी")
    assert not PROMISES_ITSELF.search("जी, मैं उन्हें बता दूँगी")
    assert ASKS_TO_COME.search("shaam ko dukaan pe aa jana")
    assert not ASKS_TO_COME.search("main kal aa jaunga")
    assert ASKS_PAYMENT.search("Will you pay today?")
    assert not ASKS_BUDGET.search("Will you pay today?")


@pytest.mark.parametrize(
    ("words", "wants"),
    [
        ("pehle batao tum robot ho kya? insaan se baat karao", True),
        ("किसी इंसान से बात कराओ", True),
        ("I want to talk to a real person", True),
        ("I don't talk to machines", True),
        ("malik se baat karke batata hoon", False),
        ("Are you a real person?", False),
        ("robot ho kya?", False),
    ],
)
def test_who_wants_a_person(words, wants):
    assert bool(WANTS_PERSON.search(words)) is wants


def test_one_hinglish_line_is_hindi():
    assert language_of("50 piece loge to 460, 100 loge to 410 padega") == "Hindi"
    assert language_of("460, GST ke saath, delivery free, 3 January") == "Hindi"
    assert language_of("500 rupees, with GST and delivery, by 3 January") == "English"


@pytest.mark.parametrize(
    ("words", "delivery"),
    [
        ("Delivery is free above 40 pieces", "extra"),
        ("50 ke upar delivery free", "extra"),
        ("delivery free for 100 or more", "extra"),
        ("40 पीस से ऊपर डिलीवरी फ्री", "extra"),
        ("delivery 10 piece pe free ho jati hai", None),
        ("Delivery is free for 20 pieces", None),
        ("Delivery is free above 2000 rupees", None),
        ("delivery is free within 40 km", None),
        ("delivery free, 430 each", None),
        ("delivery free on 2 January", None),
        ("30 January par delivery free", None),
        ("delivery free by the 30th", None),
        ("30 tareekh ko delivery free", None),
        ("5000 se upar delivery free", None),
        ("600 pieces se upar delivery free", "extra"),
    ],
)
def test_free_delivery_for_larger_orders_only(words, delivery):
    assert conditions_said(words, 20).get("delivery") == delivery


def test_a_minimum_that_was_not_answered_is_asked_about_again(db, task, new_talk, say_offer):
    talk = new_talk("Bulk")
    words = "430 each last price, 1 January tak, minimum order 60 pieces"
    assert say_offer(talk, 430, original_words=words, final=True)["move"] == "ASK_TERMS"
    # They speak of something else, so nobody knows yet.
    other = "GST is included and delivery is free"
    assert say_offer(talk, 430, original_words=other)["move"] == "ASK_TERMS"
    assert say_offer(talk, 430, original_words="bill bhi milega")["move"] == "DECLINE"
    db.execute("UPDATE conversations SET state = 'finished', outcome = 'no_offer'")
    facts = gather_facts(db, task)
    assert "Bulk sells only 60 or more, at ₹430 each." in write_report(facts, "English")
    assert "कम से कम 60" in write_report(facts, "Hindi")


@pytest.mark.parametrize(
    ("words", "delivery"),
    [
        ("डिलीवरी 2 तारीख", None),
        ("delivery 2 tareekh tak", None),
        ("डिलीवरी नहीं है", "none"),
        ("delivery nahi, khud le jana", "none"),
        ("aap shop se utha lena, delivery ka system nahi", "none"),
    ],
)
def test_a_delivery_day_is_no_pickup(words, delivery):
    assert only_what_was_said(Terms(delivery="none"), words, {"delivery"}).delivery == delivery


def test_the_smallest_order_is_no_price(db, new_talk, say_offer):
    talk = new_talk("Dozen shop")
    first = "dozen mein hi bechte hain, ek dozen 2400, 1 January tak"
    say_offer(talk, 200, original_words=first)
    say_offer(talk, 108, original_words="nahi, 108 lena padega", earlier_words=[first])
    assert db.execute("SELECT price_paise FROM offers WHERE valid = 1").fetchone()[0] == 20000
    terms = json.loads(db.execute("SELECT terms FROM offer_terms").fetchone()[0])
    assert terms["least"] == 108


@pytest.mark.parametrize(
    ("words", "gst", "delivery"),
    [
        ("500 rupees, with GST and delivery, by 3 January", "included", "included"),
        ("460, GST ke saath, delivery free, 3 January", "included", "included"),
        ("GST ke saath 460 lagega", "included", None),
        ("GST aur delivery shamil hai", "included", "included"),
        ("500, जीएसटी और डिलीवरी के साथ", "included", "included"),
        ("free delivery, 500 each", None, "included"),
        ("500 with GST bill", None, None),
        ("60 loge to delivery free", None, None),
        ("pehle delivery free thi, ab nahi", None, None),
        ("local mein delivery free, bahar ka 500", None, None),
        ("500 with GST, delivery is extra", "included", "extra"),
        ("GST ke saath 18% alag lagega", "extra", None),
        ("delivery is not free", None, "extra"),
        ("delivery free above 100 pieces", None, None),
        ("do you want it with GST and delivery?", None, None),
        ("not with GST", None, None),
        ("if you pay today, with GST and delivery", "included", "included"),
        ("with delivery charge 200", None, "extra"),
    ],
)
def test_what_is_plainly_in_the_price(words, gst, delivery):
    told = only_what_was_said(Terms(), words, set())
    assert (told.gst, told.delivery) == (gst, delivery)


@pytest.mark.parametrize(
    ("words", "sent", "price", "gst"),
    [
        ("440 hai, GST ke saath 519 ho jayega, 1 January tak", 440, 440, "extra"),
        ("440 hai GST ke saath 519 ho jayega", 519, 440, "extra"),
        ("440, with GST it is 520", 440, 440, "extra"),
        ("GST ke saath 520 padega, warna 440", 440, 440, "extra"),
        ("519 with GST, 440 without", 440, 440, "extra"),
        ("460 GST ke saath", 460, 460, "included"),
        ("500 tha, GST ke saath 450 kar diya", 450, 450, "included"),
    ],
)
def test_a_price_with_and_without_gst(db, new_talk, say_offer, words, sent, price, gst):
    # The model may well say that the lower price has GST in it.
    say_offer(new_talk("City", terms=False), sent, original_words=words, gst="included")
    saved = db.execute("SELECT price_paise FROM offers WHERE valid = 1").fetchone()[0]
    terms = json.loads(db.execute("SELECT terms FROM offer_terms").fetchone()[0])
    assert (saved, terms["gst"]) == (price * 100, gst)
    if gst == "extra":
        assert terms["gst_percent"] == 18


def test_a_price_with_gst_after_the_price_without(db, new_talk, say_offer):
    talk = new_talk("City", terms=False)
    say_offer(talk, 440, original_words="440 each, 1 January tak")
    say_offer(talk, 519, original_words="GST ke saath 519 ho jayega", gst="included")
    say_offer(talk, 430, original_words="chalo 430 last", final=True)
    saved = db.execute("SELECT price_paise FROM offers WHERE valid = 1").fetchone()[0]
    terms = json.loads(db.execute("SELECT terms FROM offer_terms").fetchone()[0])
    assert (saved, terms["gst"], terms["gst_percent"]) == (43000, "extra", 18)


@pytest.mark.parametrize(
    ("words", "sent", "price"),
    [
        ("22 thousand last", 22000, 440),
        ("chalo 21500", 21500, 430),
        ("बाईस हज़ार आखिरी", 22000, 440),
        ("No, 22 thousand for the full lot, 440 each", 22000, 440),
        ("ek ka 440, total 22000", 22000, 440),
        ("440 last", 440, 440),
        ("900 lagega ek ka", 900, 900),
        ("500 nahi 450 laga lo", 450, 450),
        ("pehle 500 tha ab 450 kar diya", 450, 450),
        ("50 pe 450, 100 pe 420", 420, 450),
        ("500 pe 10% discount", 500, 450),
        ("500 less 10 percent", 500, 450),
        ("10% discount de dunga 500 pe", 500, 450),
        ("500 pe 2% cash discount", 500, 500),
    ],
)
def test_the_price_for_this_order(db, new_talk, say_offer, words, sent, price):
    talk = new_talk("City")
    say_offer(talk, 470, original_words="470, 1 January tak")
    say_offer(talk, sent, original_words=words)
    saved = db.execute("SELECT price_paise FROM offers WHERE valid = 1").fetchone()[0]
    assert saved == price * 100


def test_a_price_for_a_larger_order_does_not_count(db, new_talk, say_offer):
    talk = new_talk("City")
    say_offer(talk, 470, original_words="470, 1 January tak")
    say_offer(talk, 420, original_words="we can do 420 if you take 100")
    assert db.execute("SELECT price_paise FROM offers WHERE valid = 1").fetchone()[0] == 47000


def test_a_yes_never_changes_the_day(db, new_talk, say_offer):
    talk = new_talk("City")
    day = "SELECT delivery_date FROM offers WHERE valid = 1"
    last = {"original_words": "440 last, 30 December tak", "final": True}
    assert say_offer(talk, 440, delivery_date="2026-12-30", **last)["move"] == "REPEAT_BACK"
    # The model sends the user's own day beside "time pe aa jayega".
    yes = "Haan ji sahi hai, delivery time pe ho jayegi"
    assert say_offer(talk, 440, confirmed=True, original_words=yes)["move"] == "HOLD"
    assert db.execute(day).fetchone()[0] == "2026-12-30"


def test_a_number_after_a_question_about_pieces(db, new_talk, say_offer):
    talk = new_talk("City")
    say_offer(talk, 440, quantity=0, original_words="440 last, 1 January tak", final=True)
    say_offer(talk, 50, quantity=0, original_words="हाँ 50 मिलेगा")
    row = db.execute("SELECT price_paise, quantity FROM offers WHERE valid = 1").fetchone()
    assert (row["price_paise"], row["quantity"]) == (44000, 50)


@pytest.mark.parametrize(
    ("words", "sent", "price"),
    [
        ("20 rupees less", 20, 450),
        ("20 rupaye kam kar dunga", 20, 450),
        ("20 रुपये और कम कर दूँगा", 20, 450),
        ("10% kam kar dunga", 10, 423),
        ("10 rupaye aur kam, 430", 10, 430),
        ("500 se 20 kam", 500, 480),
        ("460, 10 kam kar diya", 460, 460),
        ("take 460, 10 off", 460, 460),
        ("460 kar diya aur kam nahi", 460, 460),
        ("discount of 20", 20, 450),
        ("isse 20 rupaye kam nahi hoga", 20, 470),
        ("20 rupees less if you pay cash", 20, 470),
        ("50 rupaye ka farak padega", 50, 470),
        ("10 pieces less", 10, 470),
        ("2 din kam", 2, 470),
        ("1 lakh ka maal hai", 100000, 470),
        ("22000 total hoga", 22000, 440),
        ("450 se kam nahi", 450, 450),
        ("440 kam karke", 440, 440),
        ("do I hear 20 less?", 20, 470),
        ("465 rupees 50 paise", 465, 465.5),
    ],
)
def test_a_cut_is_not_the_price(db, new_talk, say_offer, words, sent, price):
    talk = new_talk("City")
    say_offer(talk, 470, original_words="470, 1 January tak")
    say_offer(talk, sent, original_words=words)
    saved = db.execute("SELECT price_paise FROM offers WHERE valid = 1").fetchone()[0]
    assert saved == round(price * 100)


def test_a_cut_without_a_known_price_is_no_price(db, new_talk, say_offer):
    say_offer(new_talk("City"), 20, original_words="20 rupees less, 1 January tak")
    assert db.execute("SELECT price_paise FROM offers WHERE valid = 1").fetchone()[0] is None


@pytest.mark.parametrize(
    ("words", "number"),
    [
        ("20 rupaye zyada lagenge", 20),
        ("20 rupees more for the cover", 20),
        ("1100", 1100),
    ],
)
def test_a_number_far_from_the_price_is_asked_about(db, new_talk, say_offer, words, number):
    talk = new_talk("City")
    price = "SELECT price_paise FROM offers WHERE valid = 1"
    say_offer(talk, 500, original_words="500, 1 January tak")
    reply = say_offer(talk, number, original_words=words)
    assert reply["move"] == "ASK_MISSING" and f"{number} rupees" in reply["say"]
    assert db.execute(price).fetchone()[0] == 50000
    # Only a clear yes makes it the price.
    say_offer(talk, number, original_words=f"arre {number} upar se")
    assert db.execute(price).fetchone()[0] == 50000
    say_offer(talk, number, original_words=f"haan ji, {number}")
    assert db.execute(price).fetchone()[0] == number * 100


@pytest.mark.parametrize(
    "words",
    [
        "Goods come from another city, it'll take some days to arrive.",
        "हाँ, दूसरे शहर से आएगा, कुछ दिन लगेंगे।",
        "हाँ जी, थोड़ा टाइम लगेगा।",
    ],
)
def test_a_vague_wait_is_no_delivery_day(db, new_talk, say_offer, words):
    talk = new_talk("City")
    say_offer(talk, 500, original_words="500")
    say_offer(talk, None, delivery_date="2027-01-01", original_words=words)
    assert db.execute("SELECT delivery_date FROM offers WHERE valid = 1").fetchone()[0] is None
    say_offer(talk, None, delivery_date="2027-01-01", original_words="1 January tak")
    assert db.execute("SELECT delivery_date FROM offers WHERE valid = 1").fetchone()[0]


def test_a_yes_about_the_pieces_agrees_to_no_day(db, new_talk, say_offer):
    """From a practice run: a shop that needs 15 days said yes to all 30 pieces."""
    talk = new_talk("City")
    heard = ["500. It'll take some days to arrive."]
    say_offer(talk, 500, original_words=heard[0], quantity=0)
    day = "SELECT delivery_date FROM offers WHERE valid = 1"
    words = "Yes, all fifty pieces I can supply."
    say_offer(talk, 500, original_words=words, earlier_words=heard)
    assert db.execute(day).fetchone()[0] is None
    no = "No, 500 is my last price."
    reply = say_offer(talk, 500, original_words=no, earlier_words=[*heard, words])
    assert reply["move"] == "ASK_MISSING" and "delivery date" in reply["say"]
    # Now only the day was asked, so a yes answers it.
    say_offer(talk, 500, original_words="Yes, that is possible.", earlier_words=[*heard, words])
    assert db.execute(day).fetchone()[0]


def test_yesterdays_rate_changes_no_day(db, new_talk, say_offer):
    """From a practice run: "कल का rate over हो गया" moved the delivery to tomorrow."""
    talk = new_talk("City")
    say_offer(talk, 510, original_words="510, 30 December tak", delivery_date="2026-12-30")
    say_offer(talk, 510, original_words="कल का rate over हो गया। 510 ही लगेगा।", delivery_date="")
    day = db.execute("SELECT delivery_date FROM offers WHERE valid = 1").fetchone()[0]
    assert day == "2026-12-30"
    assert day_relative("कल भेज दूँगा", date(2026, 12, 25)) == date(2026, 12, 26)


@pytest.mark.parametrize(
    ("words", "first"),
    [
        ("हाँ, सब सही है। payment पहले आना चाहिए, वरना deal cancel।", True),
        ("पेमेंट पहले चाहिए", True),
        ("Payment first, then goods.", True),
        ("पैसे बाद में, माल पहले", False),
        ("Payment पहले किसने किया था?", False),
        ("पहले payment की बात बाद में करेंगे", False),
    ],
)
def test_payment_first_is_a_condition(words, first):
    assert (conditions_said(words, 1).get("advance_percent") == 100) is first
