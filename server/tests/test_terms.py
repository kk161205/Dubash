"""What an offer includes: only the supplier's own words count, and the whole cost decides."""

import json
from dataclasses import replace

import pytest

from dubash.api.tools import RecordOffer, read_terms
from dubash.chat import claims_unknown_terms
from dubash.desk.jobs import count_of
from dubash.desk.offers import best_offers
from dubash.desk.terms import Needs, Terms, load_terms, only_what_was_said, questions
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
    # 650 and 18% is 767 in the end.
    make_offer(db, new_talk, confirmed_offer, "Extra", 650, gst="extra", delivery="included")
    assert say_offer(new_talk("Supplier 2"), 740, **ASKED)["move"] == "ASK_LOWER"
    make_offer(db, new_talk, confirmed_offer, "All in", 690, gst="included", delivery="included")
    told = say_offer(new_talk("Supplier 3"), 740, **ASKED)
    assert told["move"] == "MENTION_RIVAL" and "690" in told["say"]


def test_a_rival_that_is_cheaper_with_everything_is_told_with_its_extras(
    db, new_talk, confirmed_offer, say_offer
):
    make_offer(db, new_talk, confirmed_offer, "Extra", 600, gst="extra", delivery="included")
    told = say_offer(new_talk("Supplier 2"), 740, **ASKED)
    assert told["move"] == "MENTION_RIVAL"
    assert "600 rupees for each piece, with delivery, with GST on top." in told["say"]


def test_a_rival_that_does_not_deliver_or_has_an_open_cost_is_not_told(
    db, new_talk, confirmed_offer, say_offer
):
    make_offer(db, new_talk, confirmed_offer, "Pick up", 500, gst="included", delivery="none")
    make_offer(db, new_talk, confirmed_offer, "Open", 500, gst="included", delivery="extra")
    assert say_offer(new_talk("Supplier 3"), 740, **ASKED)["move"] == "ASK_LOWER"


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


def test_a_drawback_of_the_best_price_is_said_with_the_close_offer(
    db, task, new_talk, confirmed_offer
):
    """From a live job: the cheapest had no bill, no warranty and a local brand, and nobody said."""
    offer = lambda *what, **terms: make_offer(db, new_talk, confirmed_offer, *what, **terms)  # noqa: E731
    offer("Verma", 600, **SETTLED, bill=False, warranty_months=0, brand="local")
    offer("City", 640, **SETTLED)
    facts = gather_facts(db, task)
    english, hindi = write_report(facts, "English"), write_report(facts, "Hindi")
    assert "gives no GST bill, gives no warranty and has a local brand" in english
    assert "City comes to ₹640 each with GST and delivery, only ₹40 more each" in english
    assert "not better" not in english
    assert "जीएसटी बिल नहीं, वारंटी नहीं, लोकल ब्रांड" in hindi and "City सिर्फ़ ₹40 ज़्यादा" in hindi


def test_at_nearly_the_same_price_the_one_with_fewer_drawbacks_wins(
    db, task, new_talk, confirmed_offer
):
    offer = lambda *what, **terms: make_offer(db, new_talk, confirmed_offer, *what, **terms)  # noqa: E731
    offer("Verma", 640, **SETTLED, bill=False, warranty_months=0)
    offer("City", 641, **SETTLED)
    assert gather_facts(db, task)["best offer"]["name"] == "City"


def test_the_price_of_one_piece_is_not_how_many_they_have(db, new_talk, say_offer):
    """From a live job: "Gupta has only 1" was said about a shop that could do the whole order."""
    talk = new_talk("Gupta")
    sent = {"final": False, "confirmed": False, "delivery_date": ""}

    def quantity():
        query = "SELECT quantity FROM offers WHERE conversation_id = ? AND valid = 1"
        return db.execute(query, (talk,)).fetchone()["quantity"]

    for words in ("बस एक piece का ₹235 लगेगा जी", "एक piece का 235", "हाँ जी, एक पीस का यही है"):
        say_offer(talk, 235, quantity=1, original_words=words, **sent)
        assert quantity() is None
    say_offer(talk, 235, quantity=0, original_words="50 pieces का order ठीक है", **sent)
    assert quantity() == 50
    say_offer(talk, 235, quantity=1, original_words="अरे, सिर्फ़ एक ही बचा है", **sent)
    assert quantity() == 1


def test_half_of_the_order_and_a_last_price_in_marathi(db, new_talk, say_offer):
    talk = new_talk("Gupta")
    sent = {"confirmed": False, "delivery_date": "2026-12-30"}
    say_offer(
        talk,
        640,
        quantity=1,
        final=False,
        original_words="640, but I have only half of what you want",
        **sent,
    )
    say_offer(talk, 640, quantity=0, final=True, original_words="शेवटचे ₹640 सांगतो", **sent)
    row = db.execute("SELECT quantity, final FROM offers WHERE valid = 1").fetchone()
    assert tuple(row) == (25, 1)


def test_a_day_comes_from_the_suppliers_words(db, new_talk, say_offer):
    """From a live job: "1 January" was saved as 1 December, and the shop was dropped."""
    talk = new_talk("Gupta")
    query = "SELECT delivery_date FROM offers WHERE valid = 1"
    sent = {"confirmed": False, "final": False, "quantity": 50}
    words = "₹540 per piece है। 1 January तक delivery हो जाएगी।"
    say_offer(talk, 540, original_words=words, delivery_date="2027-12-01", **sent)
    assert db.execute(query).fetchone()[0] == "2027-01-01"
    say_offer(talk, 530, original_words="₹530 लगेगा", delivery_date="2026-12-29", **sent)
    assert db.execute(query).fetchone()[0] == "2027-01-01"


def test_faults_from_the_practice_jobs(db, new_talk, say_offer):
    talk = new_talk("Bedsheets", terms=False)
    sent = {"confirmed": False, "final": False, "quantity": 50}
    query = "SELECT price_paise, quantity FROM offers WHERE valid = 1"
    words = "Rate fixed hai, five twenty. 31 December tak sab 50 deliver kar dunga."
    say_offer(talk, 520, original_words=words, **sent)
    assert load_terms(db, talk).delivery_paise is None
    # "Yes, tell me" answers nothing about GST.
    say_offer(talk, 520, original_words="Yes, tell me.", gst="included", gst_bill="yes", **sent)
    assert load_terms(db, talk).gst is None and load_terms(db, talk).bill is None
    # Nobody named 2,500, and a price for all is not the price of one.
    say_offer(talk, 2500, original_words="वारंटी एक साल है। लेना है तो बोलो", **sent)
    assert db.execute(query).fetchone()["price_paise"] == 52000
    # 6,300 after 520 is asked about first. The model had divided it by six.
    say_offer(talk, 1050, original_words="My price is 6300.", **sent)
    assert db.execute(query).fetchone()["price_paise"] == 52000
    say_offer(talk, 6300, original_words="Yes, 6300.", **sent)
    assert db.execute(query).fetchone()["price_paise"] == 630000


def test_a_size_does_not_grow_with_the_count():
    assert count_of(1, "750 W mixer") == "one 750 W mixer"
    assert count_of(8, "20 litre cans") == "8 pieces of 20 litre cans"
    assert count_of(50, "chairs") == "50 chairs"


@pytest.mark.parametrize(
    ("words", "gst", "bill", "delivery"),
    [
        ("GST nahi lagta, slip milegi", "none", False, None),
        ("GST bill nahi milega, parchi de denge", "none", False, None),
        ("No GST bill, only a plain slip.", "none", False, None),
        ("सगळं धरून", "included", None, "included"),
        ("चारशे ऐंशी, सगळं धरून, उद्या पोचवतो. खरंच घेणार ना?", "included", None, "included"),
        ("सगळं धरून?", None, None, None),
        ("sab mila ke", "included", None, "included"),
        ("GST alag se nahi, included hai", "included", None, None),
    ],
)
def test_what_a_slip_and_everything_mean(words, gst, bill, delivery):
    """From a live try: a slip was saved as a GST bill."""
    claimed = Terms(gst="extra" if gst == "none" else None, bill=True if bill is False else None)
    found = only_what_was_said(claimed, words, {"gst", "bill", "delivery"})
    assert (found.gst, found.bill, found.delivery) == (gst, bill, delivery)


@pytest.mark.parametrize(
    ("words", "claimed", "expected"),
    [
        ("haan", Terms(gst="extra", delivery="extra"), ("included", None, "included")),
        ("जी हाँ।", Terms(), ("included", None, "included")),
        ("khud le jao, slip milegi", Terms(), ("none", False, "none")),
        ("ख़ुद ले जाना होगा, पर्ची मिलेगी", Terms(delivery="included"), ("none", False, "none")),
        ("delivery nahi lagegi alag se", Terms(delivery="included"), (None, None, "included")),
    ],
)
def test_short_answers_to_gst_and_delivery(words, claimed, expected):
    found = only_what_was_said(claimed, words, {"gst", "delivery"})
    assert (found.gst, found.bill, found.delivery) == expected


def test_a_yes_about_gst_agrees_to_no_day(db, new_talk, say_offer):
    """From a live try: the user's own last day was saved after "haan"."""
    talk = new_talk("Supplier 1", terms=False)
    say_offer(talk, 480, original_words="480 for one", delivery_date=None)
    say_offer(talk, 480, original_words="haan")
    row = db.execute("SELECT delivery_date FROM offers WHERE valid = 1").fetchone()
    assert row["delivery_date"] is None


def test_a_gst_bill_does_not_mean_that_gst_is_extra():
    asked = {"gst", "bill"}
    heard = Terms(gst="extra", bill=True)
    assert only_what_was_said(heard, "GST bill मिलेगा।", asked).gst is None
    assert only_what_was_said(heard, "GST 18% ऊपर लगेगा।", asked).gst == "extra"
    assert only_what_was_said(heard, "Not included, sir.", asked).gst == "extra"


def test_what_is_sure_counts_beside_what_is_not():
    """From a practice run: the owner had to be asked, and the warranty was forgotten."""
    heard = Terms(gst="included", bill=True, delivery="included", warranty_months=6)
    words = "GST included है। Proper GST bill मिलेगा। Warranty 6 months है। Owner से पूछकर बताता हूँ।"
    found = only_what_was_said(heard, words, {"gst", "bill", "delivery", "warranty"})
    assert found == Terms(gst="included", bill=True, warranty_months=6)
    assert only_what_was_said(heard, "पूछकर बताता हूँ।", {"gst", "delivery"}) == Terms()


def test_an_answer_about_gst_says_nothing_about_delivery():
    heard = Terms(gst="extra", gst_percent=18, delivery="included")
    asked = {"gst", "delivery"}
    assert only_what_was_said(heard, "GST of 18% comes on top.", asked).delivery is None
    # "Yes" is about the GST that they name.
    for words in ("हाँ, GST के साथ।", "Yes, the price is with GST.", "Haan ji, pakka bill milega"):
        assert only_what_was_said(heard, words, asked).delivery is None
    assert only_what_was_said(heard, "हाँ, दोनों इसी में हैं", asked).delivery == "included"


def test_a_share_in_words():
    for words in ("Delivery cost price के ऊपर आठ percent लगेगा।", "Delivery is eight percent extra."):
        assert only_what_was_said(Terms(), words, set()).delivery_percent == 8


def test_the_delivery_share_is_read_from_the_words():
    words = "एक का दाम 275 है। Delivery का खर्च price के ऊपर 3% लगेगा। 30 की delivery हो जाएगी।"
    terms = only_what_was_said(Terms(), words, set())
    assert (terms.delivery, terms.delivery_percent, terms.delivery_paise) == ("extra", 3, None)
    assert only_what_was_said(Terms(), "Free delivery, GST 18% extra", set()).delivery == "included"


@pytest.mark.parametrize(
    ("words", "delivery"),
    [
        ("40 कुर्सियों की डिलीवरी शनिवार 2 जनवरी तक हो जाएगी। दाम ₹320 है।", None),
        ("320, delivery by Saturday", None),
        ("Yes, I can deliver 40 by 2 January. It is ₹320.", None),
        ("₹320 with delivery", "included"),
        ("दाम ₹320 है, GST शामिल है। डिलीवरी 2 जनवरी तक।", None),
        ("₹320 with GST. Delivery by Saturday.", None),
        ("₹320 with GST and delivery", "included"),
        ("Delivery is free", "included"),
        ("डिलीवरी इसी दाम में है", "included"),
        ("डिलीवरी शामिल है", "included"),
        ("delivery ka kuch nahi lagega", "included"),
        ("हमारी तरफ़ से डिलीवरी हो जाएगी", "included"),
    ],
)
def test_delivery_is_included_only_if_the_shop_says_so(words, delivery):
    assert only_what_was_said(Terms(delivery="included"), words, set()).delivery == delivery


@pytest.mark.parametrize(
    "words",
    [
        "हाँ, शायद। bill के बारे में भी पक्का नहीं जानता।",
        "GST bill मिलेगा। शायद।",
        "We give a GST bill. Not sure.",
    ],
)
def test_a_doubt_about_the_bill_is_not_a_yes(words):
    assert only_what_was_said(Terms(bill=True), words, {"bill"}) == Terms()


FREE = Terms(gst="included", bill=True, delivery="included", warranty_months=12)
ALL_ASKED = {"gst", "bill", "delivery", "warranty"}


@pytest.mark.parametrize(
    ("words", "percent"),
    [
        ("आठ प्रतिशत डिलीवरी अलग", 8),
        ("delivery ka dhai percent lagega", 2.5),
        ("डिलीवरी साढ़े तीन परसेंट ऊपर", 3.5),
        ("सब में GST है, delivery का अलग", None),
        ("GST इसी में है और delivery अलग से", None),
        ("Delivery is not included", None),
        ("delivery free nahi hai", None),
        ("डिलीवरी का खर्चा आपका", None),
        ("GST ke saath, delivery ke bina", None),
        ("With GST, freight at actuals", None),
        ("Delivery kuch percent alag", None),
    ],
)
def test_a_clear_extra_for_delivery_beats_the_model(words, percent):
    terms = only_what_was_said(FREE, words, ALL_ASKED)
    assert (terms.delivery, terms.delivery_percent) == ("extra", percent)
    assert terms.delivery_paise is None


@pytest.mark.parametrize(
    "words",
    [
        "Delivery का अलग से कुछ नहीं",
        "GST 18% extra, delivery free",
        "Delivery free, 50% advance चाहिए",
        "Delivery इसी में, 100% पक्का",
        "GST extra, no delivery charge",
        "delivery upar 3rd floor tak free",
        "delivery bhi isi mein hai, GST alag",
    ],
)
def test_free_delivery_stays_free(words):
    assert only_what_was_said(FREE, words, ALL_ASKED).delivery == "included"


@pytest.mark.parametrize(
    "words",
    ["GST अठारह परसेंट अलग", "GST का bill मिलेगा, 18% ऊपर से", "GST not included", "GST alag lagega"],
)
def test_a_clear_extra_for_gst_beats_the_model(words):
    assert only_what_was_said(FREE, words, ALL_ASKED).gst == "extra"


@pytest.mark.parametrize("words", ["GST का अलग से कुछ नहीं", "GST bill अलग से मिलेगा", "GST शामिल है"])
def test_included_gst_stays_included(words):
    assert only_what_was_said(FREE, words, ALL_ASKED).gst == "included"


@pytest.mark.parametrize(
    ("words", "months"),
    [
        ("Warranty 6 months है।", 6),
        ("वारंटी छह महीने की है", 6),
        ("Warranty of two years", 24),
        ("डेढ़ साल की वारंटी", 18),
        ("6 महीने", 6),
        ("Warranty नहीं है", 0),
        ("Warranty company deti hai, saal bhar", 12),
        ("हम 10 साल से काम कर रहे हैं", 12),
        ("Warranty 6 months. Delivery in 2 months", 6),
    ],
)
def test_the_length_in_the_words_beats_the_model(words, months):
    assert only_what_was_said(FREE, words, ALL_ASKED).warranty_months == months


def test_bilkul_is_no_bill():
    assert only_what_was_said(FREE, "हाँ, बिल्कुल सही है।", ALL_ASKED).delivery == "included"
    assert only_what_was_said(FREE, "बिलकुल", set()).bill is None


@pytest.mark.parametrize(
    ("silent", "english", "hindi"),
    [
        (None, "Cheap did not mention one.", "Cheap ने वारंटी के बारे में कुछ नहीं बताया।"),
        (0, "But Cheap gives no warranty.", "ध्यान दीजिए: वारंटी नहीं।"),
    ],
)
def test_the_report_names_what_a_little_more_buys(
    db, task, new_talk, confirmed_offer, silent, english, hindi
):
    """From an outside tester: ₹225 was the best, and nobody said why ₹245 was not."""
    all_in = {"gst": "included", "delivery": "included"}
    make_offer(db, new_talk, confirmed_offer, "Cheap", 600, warranty_months=silent, **all_in)
    make_offer(db, new_talk, confirmed_offer, "Better", 650, warranty_months=1, **all_in)
    facts = gather_facts(db, task)
    said = write_report(facts, "English")
    assert "The best offer is from Cheap" in said and english in said
    assert "₹50 more" in said and "gives 1 month of warranty" in said
    assert said.endswith(
        "If you prefer Better, just say the name."
        " Nothing is agreed yet. Shall I go ahead with Cheap?"
    )
    said = write_report(facts, "Hindi")
    assert hindi in said and "Better" in said and "₹50 ज़्यादा" in said
    assert "1 महीने की वारंटी देते हैं" in said


@pytest.mark.parametrize(
    "words",
    [
        "Can you take it today? It is ₹325.",
        "If you take it now, 320.",
        "Will you take it?",
        "You must take it today at this price.",
        "You have to take it all.",
        "Delivery is included. You take it today, okay.",
    ],
)
def test_take_it_is_no_pick_up(words):
    assert only_what_was_said(FREE, words, ALL_ASKED).delivery != "none"


@pytest.mark.parametrize(
    "words",
    [
        "You have to take it yourself.",
        "You must collect it.",
        "You can pick it up from the shop.",
        "Take it from our godown.",
        "खुद आके ले जाना।",
        "We don't deliver.",
    ],
)
def test_a_real_pick_up(words):
    assert only_what_was_said(FREE, words, ALL_ASKED).delivery == "none"


@pytest.mark.parametrize(
    ("brand", "kept"),
    [
        ("a well-known company", None),
        ("अच्छी कंपनी", None),
        ("Local", "Local"),
        ("Nilkamal", "Nilkamal"),
    ],
)
def test_a_brand_needs_a_name(brand, kept):
    assert read_terms(RecordOffer(conversation_id="c", brand=brand)).brand == kept


@pytest.mark.parametrize(
    ("words", "gst"),
    [
        ("450 रुपये, GST जोड़ना पड़ेगा", "extra"),
        ("GST जोड़ लीजिए", "extra"),
        ("आपको GST देना पड़ेगा", "extra"),
        ("GST jodna padega", "extra"),
        ("You have to add GST", "extra"),
        ("GST जोड़ दिया है", "included"),
        ("इसमें GST जुड़ा है", "included"),
        ("GST जोड़ने की ज़रूरत नहीं", "included"),
        ("GST नहीं देना पड़ेगा", "none"),
        ("We have added GST", "included"),
    ],
)
def test_gst_that_must_be_added_is_not_included(words, gst):
    assert only_what_was_said(Terms(gst="included"), words, {"gst"}).gst == gst


def test_a_dearer_offer_with_a_drawback_of_its_own_is_still_explained(
    db, task, new_talk, confirmed_offer
):
    """From the critic's live jobs: 6 months of warranty stayed unsaid, because of a local brand."""
    all_in = {"gst": "included", "delivery": "included"}
    make_offer(db, new_talk, confirmed_offer, "City", 640, warranty_months=0, **all_in)
    make_offer(
        db, new_talk, confirmed_offer, "Sharma", 675, warranty_months=6, brand="local", **all_in
    )
    facts = gather_facts(db, task)
    said = write_report(facts, "English")
    assert "But City gives no warranty. Sharma comes to ₹675" in said
    assert "gives 6 months of warranty. But Sharma has a local brand." in said
    said = write_report(facts, "Hindi")
    assert "6 महीने की वारंटी" in said and "पर Sharma: लोकल ब्रांड।" in said


def test_an_offer_without_a_drawback_is_named_before_one_with_it(
    db, task, new_talk, confirmed_offer
):
    all_in = {"gst": "included", "delivery": "included"}
    make_offer(db, new_talk, confirmed_offer, "City", 600, **all_in)
    make_offer(
        db, new_talk, confirmed_offer, "Sharma", 640, warranty_months=6, brand="local", **all_in
    )
    make_offer(db, new_talk, confirmed_offer, "Gupta", 660, warranty_months=6, **all_in)
    assert gather_facts(db, task)["instead"]["name"] == "Gupta"


def test_a_wish_for_a_warranty_asks_every_shop_and_drops_none():
    needs = Needs(asks_warranty=True)
    known = Terms(gst="included", delivery="included")
    assert list(questions(known, needs, True)) == ["warranty"]
    assert not questions(replace(known, warranty_months=0), needs, True)
    assert not known.problems(needs) and needs.in_words() == []


def test_every_repairer_is_asked_what_a_comparison_needs():
    asks = questions(Terms(), Needs(), goods=False)
    assert list(asks) == ["gst", "warranty"]
    assert not questions(Terms(gst="none", warranty_months=3), Needs(), goods=False)


@pytest.mark.parametrize(
    ("months", "english", "hindi"),
    [
        (12, "It comes with 12 months of warranty.", "इसमें 12 महीने की वारंटी है।"),
        (0, "It comes without a warranty.", "इसमें वारंटी नहीं है।"),
        (None, "They did not say anything about a warranty.", "उन्होंने कुछ नहीं बताया।"),
    ],
)
def test_the_best_offer_tells_its_warranty_when_the_user_spoke_of_one(
    db, task, new_talk, confirmed_offer, months, english, hindi
):
    all_in = {"gst": "included", "delivery": "included"}
    make_offer(db, new_talk, confirmed_offer, "City", 640, warranty_months=months, **all_in)
    assert english not in write_report(gather_facts(db, task), "English")
    db.execute("UPDATE tasks SET needs = '{\"asks_warranty\": true}'")
    facts = gather_facts(db, task)
    told = write_report(facts, "English")
    assert english in told or (months == 0 and "But City gives no warranty." in told)
    told = write_report(facts, "Hindi")
    assert hindi in told or (months == 0 and "ध्यान दीजिए" in told)


def test_a_warranty_is_not_told_twice(db, task, new_talk, confirmed_offer):
    all_in = {"gst": "included", "delivery": "included"}
    make_offer(db, new_talk, confirmed_offer, "City", 640, **all_in)
    make_offer(db, new_talk, confirmed_offer, "Sharma", 660, warranty_months=6, **all_in)
    db.execute("UPDATE tasks SET needs = '{\"asks_warranty\": true}'")
    facts = gather_facts(db, task)
    assert "City did not mention one" in write_report(facts, "English")
    assert "They did not say" not in write_report(facts, "English")
    assert write_report(facts, "Hindi").count("कुछ नहीं बताया") == 1


def test_a_no_about_something_else_puts_no_gst_on_top():
    asked = {"gst", "bill", "delivery", "warranty"}
    words = "जी, bill सब GST वाला है। warranty 24 months की है। नहीं। नहीं, और कोई बात नहीं।"
    assert only_what_was_said(Terms(gst="extra"), words, asked).gst is None
    words = "GST का बिल मिलेगा। अलग से लगेगा।"
    assert only_what_was_said(Terms(gst="extra"), words, asked).gst == "extra"


@pytest.mark.parametrize(
    ("words", "gst"),
    [
        ("Delivery की cost price के ऊपर four percent लगेगी। बाकी सब included है।", "extra"),
        ("4% extra for delivery, the rest is included.", "extra"),
        ("डिलीवरी 4% अलग। बाकी सब included है, GST भी शामिल है।", "included"),
        ("नहीं, सब included है।", "included"),
    ],
)
def test_the_rest_is_included_does_not_take_the_gst_back(db, new_talk, say_offer, words, gst):
    talk = new_talk("City", terms=False)
    say_offer(talk, 600, **ASKED)
    say_offer(talk, 600, gst="extra", gst_percent=18, original_words="GST 18% ऊपर से लगेगा।")
    say_offer(talk, 600, gst="included", original_words=words)
    assert load_terms(db, talk).gst == gst
