"""U3 and U4, and one whole negotiation with three suppliers."""

import json
import re

import pytest
from conftest import LIMIT_PAISE

from dubash.desk.brief import LimitInText, build_brief
from dubash.desk.offers import agrees, best_offers, rivals_told


def test_worked_example(db, task, new_talk, say_offer, confirmed_offer):
    one, two, three = (new_talk(f"Supplier {n}") for n in (1, 2, 3))

    first = say_offer(one, 720)
    assert first["move"] == "ASK_LOWER" and "Name no price yourself" in first["say"]
    second = say_offer(one, 700, original_words="₹700")
    assert second["move"] == "ASK_LOWER" and "very last price" in second["say"]
    assert say_offer(one, 700, original_words="₹700")["move"] == "REPEAT_BACK"
    assert confirmed_offer(one, 680)["move"] == "HOLD"

    told = say_offer(two, 740, original_words="₹740 each, by 1 January")
    assert (told["move"], told["rival_price_rupees"]) == ("MENTION_RIVAL", "680")
    assert "Supplier 1" not in json.dumps(told)
    assert say_offer(two, 690, original_words="₹690")["move"] == "ASK_LOWER"
    assert confirmed_offer(two, 650)["move"] == "HOLD"

    assert say_offer(three, 800, original_words="₹800")["rival_price_rupees"] == "650"
    assert say_offer(three, 780, original_words="₹780")["move"] == "ASK_LOWER"
    assert confirmed_offer(three, 760)["move"] == "DECLINE"

    assert [row["price_paise"] for row in best_offers(db, task)] == [65000, 68000]


def test_agent_cannot_skip_repeating_back(new_talk, say_offer):
    talk = new_talk("Supplier 1")
    assert say_offer(talk, 650, confirmed=True, final=True)["move"] == "REPEAT_BACK"
    assert say_offer(talk, 650, confirmed=True, final=True)["move"] == "HOLD"


@pytest.mark.parametrize(
    "words",
    [
        "जी, एक का दाम ₹720 है।",
        "It is ₹720 for one piece.",
        "नहीं, ये सही नहीं है",
        "Not right",
        "नहीं। सही दाम ₹720 है।",
        "जी नहीं। सही दाम ₹720 है।",
        "ठीक है, सोचकर बताता हूँ।",
        "Is that right?",
        "Nahi ji, do sau piece hain. Haan, yeh sahi hai.",
        None,
    ],
)
def test_repeating_the_price_is_not_a_yes(db, new_talk, say_offer, words):
    """From a real test: the agent claimed a yes and a last price that nobody had said."""
    talk = new_talk("Supplier 1")
    say_offer(talk, 720)
    db.execute("UPDATE conversations SET price_asks = 4")
    say_offer(talk, 720)
    reply = say_offer(talk, 720, confirmed=True, final=True, original_words=words)
    assert reply["move"] == "REPEAT_BACK"
    assert tuple(db.execute("SELECT confirmed, final FROM offers").fetchone()) == (0, 0)


@pytest.mark.parametrize(
    "words",
    [
        "Yes, that is correct.",
        "हाँ जी, इससे कम नहीं होगा",
        "ji haan sahi hai",
        "Haan ji, bilkul sahi hai. Isse zyada kuch promise nahi kar sakta.",
    ],
)
def test_a_clear_yes_counts(new_talk, say_offer, words):
    talk = new_talk("Supplier 1")
    say_offer(talk, 680, final=True)
    assert say_offer(talk, 680, confirmed=True, original_words=words)["move"] == "HOLD"


def test_a_yes_while_bargaining_confirms_nothing(db, new_talk, say_offer):
    talk = new_talk("Supplier 1")
    say_offer(talk, 720)
    reply = say_offer(talk, 720, confirmed=True, original_words="Yes, it is 720 rupees.")
    assert reply["move"] == "ASK_LOWER"
    assert db.execute("SELECT confirmed FROM offers").fetchone()[0] == 0


def test_after_agreeing_to_the_named_price_only_the_last_price_is_asked_for(new_talk, say_offer):
    talk = new_talk("Supplier 1")
    say_offer(talk, 720, original_words="₹720 लगेगा, 1 जनवरी तक")
    agreed = say_offer(talk, 650, original_words="ठीक है, ₹650 में ले लो")
    assert agreed["move"] == "ASK_LOWER" and "very last price" in agreed["say"]
    # A lower answer is taken, and nobody is asked twice.
    assert say_offer(talk, 640, original_words="चलो ₹640 कर दो")["move"] == "REPEAT_BACK"


@pytest.mark.parametrize(
    ("words", "claimed", "price"),
    [
        ("650 rupees is not possible.", 650, 72000),
        ("₹650? नहीं जी, ₹700 लगेगा।", 650, 70000),
        ("No, 700 rupees is the least.", 650, 70000),
        ("₹720 से कम नहीं होगा।", 720, 72000),
    ],
)
def test_a_price_that_was_turned_down_is_not_an_offer(
    db, new_talk, say_offer, words, claimed, price
):
    talk = new_talk("Supplier 1")
    say_offer(talk, 720, original_words="₹720 लगेगा")
    say_offer(talk, claimed, original_words=words)
    assert db.execute("SELECT price_paise FROM offers WHERE valid = 1").fetchone()[0] == price


def test_quick_repeats_in_a_voice_call_are_one_round(db, new_talk, say_offer):
    talk = new_talk("Supplier 1")
    db.execute("UPDATE conversations SET session_type = 'voice'")
    said = [say_offer(talk, 720, quantity=many)["say"] for many in (0, 50, 200)]
    assert len(set(said)) == 1
    assert db.execute("SELECT price_asks FROM conversations").fetchone()[0] == 1


def test_a_quick_repeat_does_not_lose_the_other_offer(db, new_talk, say_offer, confirmed_offer):
    """From a voice talk: the second save replaced the rival, so nobody heard of it."""
    confirmed_offer(new_talk("Supplier 1"), 680)
    talk = new_talk("Supplier 2")
    db.execute("UPDATE conversations SET session_type = 'voice'")
    words = "एक का दाम ₹720 है।"
    said = [
        say_offer(talk, 720, delivery_date=day, original_words=words)
        for day in (None, "2027-01-01")
    ]
    assert {one["move"] for one in said} == {"MENTION_RIVAL"}
    assert {one["rival_price_rupees"] for one in said} == {"680"}


def test_the_last_price_is_asked_for_once(new_talk, say_offer):
    """From a voice talk: "₹83 ही लगेगा" got the same question again."""
    talk = new_talk("Supplier 1")
    words = "1 जनवरी तक ₹{} ही लगेगा"
    moves = [
        say_offer(talk, price, original_words=words.format(price)) for price in (890, 860, 830)
    ]
    assert [one["move"] for one in moves] == ["ASK_LOWER", "ASK_LOWER", "REPEAT_BACK"]
    assert ["very last price" in one["say"] for one in moves] == [False, True, False]


def test_without_a_yes_dubash_stops_asking(db, task, new_talk, say_offer):
    talk = new_talk("Supplier 1")
    moves = [
        say_offer(talk, 680, original_words="₹680, by 1 January, hmm")["move"] for _ in range(6)
    ]
    assert moves == ["ASK_LOWER"] * 2 + ["REPEAT_BACK"] * 3 + ["HOLD"]
    assert best_offers(db, task) == []


def test_the_words_of_the_yes_are_kept(db, new_talk, say_offer, confirmed_offer):
    talk = new_talk("Supplier 1")
    confirmed_offer(talk, 720)
    say_offer(talk, 720, original_words="I cannot go lower.")
    assert db.execute("SELECT original_words FROM offers").fetchone()[0].startswith("Yes")


def test_known_terms_are_kept_and_the_real_price_wins(db, new_talk, say_offer):
    talk = new_talk("Supplier 1")
    say_offer(talk, 72000, original_words="₹720 लगेगा, 1 January तक")
    said = "50 pieces for 680 rupees"
    reply = say_offer(talk, 0, quantity=0, delivery_date="", original_words=said)
    assert reply["move"] == "ASK_LOWER"
    reply = say_offer(talk, 680, final=True)
    assert reply["move"] == "REPEAT_BACK" and "680 rupees" in reply["say"]
    assert "by 1 January, with GST, with delivery." in reply["say"]
    prices = [row[0] for row in db.execute("SELECT price_paise FROM offers ORDER BY rowid")]
    assert prices == [72000, 68000]


def test_changed_price_must_be_confirmed_again(db, task, new_talk, say_offer, confirmed_offer):
    talk = new_talk("Supplier 1")
    confirmed_offer(talk, 680)
    assert say_offer(talk, 690, original_words="₹690 is my last price")["move"] == "REPEAT_BACK"
    assert best_offers(db, task) == []


def test_a_supplier_who_will_not_move_is_asked_only_twice(new_talk, say_offer):
    talk = new_talk("Supplier 1")
    moves = [say_offer(talk, 680, confirmed=True)["move"] for _ in range(4)]
    assert moves == ["ASK_LOWER", "ASK_LOWER", "REPEAT_BACK", "HOLD"]


@pytest.mark.parametrize("problem", ["same", "unconfirmed", "withdrawn", "late", "too_few"])
def test_rival_that_must_not_be_mentioned(db, new_talk, say_offer, confirmed_offer, problem):
    other = new_talk("Supplier 1")
    if problem == "same":
        contact = db.execute("SELECT contact_id FROM conversations").fetchone()[0]
    if problem == "unconfirmed":
        say_offer(other, 600)
    else:
        confirmed_offer(other, 600)
    if problem == "late":
        db.execute("UPDATE offers SET delivery_date = '2027-01-02'")
    if problem == "too_few":
        db.execute("UPDATE offers SET quantity = 49")
    if problem == "withdrawn":
        db.execute("UPDATE offers SET valid = 0")
    talk = new_talk("Supplier 2")
    if problem == "same":
        db.execute("UPDATE conversations SET contact_id = ? WHERE id = ?", (contact, talk))
    assert say_offer(talk, 740)["move"] == "ASK_LOWER"


def test_no_reply_or_brief_contains_the_limit(db, new_talk, api, confirmed_offer, say_offer):
    """The limit is 700 rupees. Nothing the agent can read may contain it."""
    seen = []
    first, second = new_talk("Supplier 1"), new_talk("Supplier 2")
    for conversation in (first, second):
        seen.append(build_brief(db, conversation).as_variables())
    seen.append(say_offer(first, None))
    seen.append(say_offer(first, 750, quantity=10, original_words="₹750, only 10 pieces"))
    seen.append(confirmed_offer(first, 690))
    seen.append(say_offer(second, 760))
    seen += [say_offer(second, 760, confirmed=True) for _ in range(5)]
    for bad in ({"conversation_id": "none"}, {"conversation_id": first, "original_words": 5}):
        seen.append(api.post("/tools/record_offer", json=bad).json())
    assert {"DECLINE", "MENTION_RIVAL", "ASK_TERMS", "ASK_MISSING"} <= {
        reply.get("move") for reply in seen
    }
    text = json.dumps(seen)
    assert "700" not in text and str(LIMIT_PAISE) not in text


@pytest.mark.parametrize("fact", ["Budget is 700 rupees", "at most ₹700", "up to 700.00"])
def test_brief_refuses_facts_that_reveal_the_limit(db, new_talk, fact):
    talk = new_talk("Supplier 1")
    db.execute("UPDATE tasks SET shareable_facts = ?", (json.dumps([fact]),))
    with pytest.raises(LimitInText):
        build_brief(db, talk)


@pytest.mark.parametrize(
    ("sent", "words", "saved"),
    [
        (720, "पूरे 50 के कुल ₹36,000 लगेंगे।", 72000),
        (36000, "It is ₹36,000 in total.", None),
        (36000, "₹36,000 total, so ₹720 each.", 36000 * 100),
        (720, "₹36,000 total, so ₹720 each.", 72000),
        (720, "₹720 each, that is the total cost.", 72000),
        (36000, "एक का दाम ₹36000 पूरे के ही लगेगा।", 72000),
        (720, "35500 पूरे के ही मेरा last price है।", 71000),
        (36000, "36020 for all of them.", None),
        (650, "₹650 सब का same rate है", 65000),
        (650, "rate ₹650 सब का एक ही है", 65000),
        (650, "₹650 for all colours", 65000),
        (650, "₹650 for everything, each piece", 65000),
        (650, "एक का 650, सब का यही rate", 65000),
        (None, "₹36000 for all, same rate for everyone", None),
        # ₹13 for a chair is not likely, so Dubash asks again.
        (650, "₹650 पूरे के", None),
    ],
)
def test_a_total_is_not_the_price_of_one_piece(db, new_talk, say_offer, sent, words, saved):
    say_offer(new_talk("Supplier 1"), sent, original_words=words)
    assert db.execute("SELECT price_paise FROM offers").fetchone()[0] == saved


@pytest.mark.parametrize(
    "words",
    [
        "I can't go below ₹680. That is my final price.",
        "I can’t go below ₹680, so that's my best.",
        "Below ₹680 is not possible.",
        "₹680 से नीचे नहीं हो पाएगा।",
    ],
)
def test_the_lowest_possible_price_is_an_offer(db, new_talk, say_offer, words):
    """From a real test: this was read as a refusal of 680."""
    talk = new_talk("Supplier 1")
    say_offer(talk, 700)
    say_offer(talk, 680, final=True, original_words=words)
    row = db.execute("SELECT price_paise, final FROM offers WHERE valid = 1").fetchone()
    assert row["price_paise"] == 68000


def test_a_yes_that_the_agent_missed_still_counts(db, new_talk, say_offer):
    talk = new_talk("Supplier 1")
    last = "₹680 ठीक है, यह आख़िरी दाम है।"
    assert say_offer(talk, 680, final=True, original_words=last)["move"] == "REPEAT_BACK"
    # The same words again are not an answer to the repeat.
    assert say_offer(talk, 680, final=True, original_words=last)["move"] == "REPEAT_BACK"
    assert say_offer(talk, 680, original_words="हाँ, सब सही है।")["move"] == "HOLD"
    assert db.execute("SELECT confirmed FROM offers WHERE valid = 1").fetchone()[0] == 1


def test_a_yes_to_something_else_does_not_confirm(new_talk, say_offer):
    talk = new_talk("Supplier 1")
    assert say_offer(talk, 720, original_words="Yes, ₹720.")["move"] == "ASK_LOWER"
    assert say_offer(talk, 720, original_words="Yes, sure, ₹720.")["move"] == "ASK_LOWER"


def test_a_no_never_mentions_money(new_talk, confirmed_offer):
    said = confirmed_offer(new_talk("Supplier 3"), 760)
    assert said["move"] == "DECLINE" and "Never mention a budget" in said["say"]


def test_terms_that_cannot_work_are_not_repeated_back(db, new_talk, say_offer):
    talk = new_talk("Supplier 1")
    db.execute("UPDATE conversations SET session_type = 'voice'")
    few = {"quantity": 30, "original_words": "₹720, but I have only 30, by 1 January"}
    assert say_offer(talk, 720, **few)["move"] == "ASK_TERMS"
    # Sarvam often calls again for the same sentence, before anyone has answered.
    assert say_offer(talk, 720, **few)["move"] == "ASK_TERMS"
    db.execute("UPDATE desk_moves SET created_at = '2026-12-01T00:00:00+00:00'")
    assert say_offer(talk, 720, **few)["move"] == "DECLINE"


def test_a_price_is_never_called_fine_while_terms_are_open(new_talk, say_offer):
    said = say_offer(new_talk("Supplier 1"), 680, delivery_date="", final=True)
    assert said["move"] == "ASK_MISSING" and "accept nothing" in said["say"]


def test_a_price_above_the_limit_goes_to_the_user(new_talk, say_offer, confirmed_offer):
    """From a real talk: the supplier gave the price that Dubash named, and got a flat no."""
    said = confirmed_offer(new_talk("Supplier 3"), 760)["say"]
    assert "will decide" in said and "will not work" not in said
    late = new_talk("Supplier 4")
    say_offer(late, 650, delivery_date="2027-01-20")
    assert "will not work out" in say_offer(late, 650, delivery_date="2027-01-20")["say"]


def test_a_corrected_price_replaces_the_agreed_one(db, new_talk, say_offer):
    talk = new_talk("Supplier 1")
    assert (
        say_offer(talk, 680, final=True, original_words="₹680 by 1 January, final")["move"]
        == "REPEAT_BACK"
    )
    again = say_offer(
        talk,
        700,
        confirmed=True,
        final=True,
        original_words="माफ़ कीजिए, ग़लत रेट देख लिया, सही दाम ₹700 है। यह आख़िरी दाम है।",
    )
    assert again["move"] == "REPEAT_BACK" and "700" in again["say"]
    offers = db.execute("SELECT price_paise, confirmed FROM offers WHERE valid = 1").fetchall()
    assert [tuple(offer) for offer in offers] == [(70000, 0)]


@pytest.mark.parametrize(
    ("words", "saved"),
    [
        ("₹690 प्रति कुर्सी है।", None),
        ("₹690 each. That is my last price.", None),
        ("₹690, 1 January तक मिल जाएगा।", "2027-01-01"),
        ("₹690, और तब तक पहुँच जाएगा।", "2027-01-01"),
    ],
)
def test_the_users_date_is_not_saved_as_the_suppliers(db, new_talk, say_offer, words, saved):
    say_offer(new_talk("Shop"), 690, original_words=words)
    assert db.execute("SELECT delivery_date FROM offers").fetchone()[0] == saved


@pytest.mark.parametrize(
    ("words", "saved"),
    [
        ("₹650 for the whole job. I can come on Sunday.", "2026-12-27"),
        ("₹650 पूरे काम का, रविवार को आ जाऊँगा।", "2026-12-27"),
        ("₹650, by 28 December.", "2026-12-28"),
        ("₹650, yes, but by 2 January.", "2027-01-02"),
        # 1 January is a Friday, so the agent was right.
        ("₹650, I will come on Friday.", "2027-01-01"),
        ("₹650. We are closed on Sunday, I will come after that.", "2027-01-01"),
        ("₹650. I can't come on Sunday, but the 1st is fine.", "2027-01-01"),
        ("₹650, Sunday or Monday, whichever day you like.", "2027-01-01"),
    ],
)
def test_the_day_that_the_supplier_named_counts(db, new_talk, say_offer, words, saved):
    """From the website: the supplier said Sunday, and Dubash repeated the user's last day."""
    say_offer(new_talk("Shop"), 650, original_words=words)
    assert db.execute("SELECT delivery_date FROM offers").fetchone()[0] == saved


def test_every_move_for_a_repair_fits_a_repair(db, task, new_talk, say_offer):
    db.execute("UPDATE tasks SET job = 'repair', item = 'the repair of a fan', quantity = 1")
    talk = new_talk("Raju")
    replies = [
        say_offer(talk, price, quantity=0, delivery_date="", original_words=words, final=last)
        for price, words, last in (
            (780, "₹780 लगेंगे", False),
            (780, "जीएसटी शामिल है, काम की वारंटी 3 महीने की है", False),
            (740, "₹740", False),
            (700, "₹700, यह आख़िरी दाम है", True),
        )
    ]
    replies.append(say_offer(talk, 700, quantity=0, original_words="कल आऊँगा"))
    moves = [reply["move"] for reply in replies]
    assert moves == ["ASK_DETAILS"] + ["ASK_LOWER"] * 2 + ["ASK_MISSING", "REPEAT_BACK"]
    # Without this, nobody could compare the offers of two repairers.
    assert "warranty on the work" in replies[0]["say"]
    assert "which day they can come" in replies[3]["say"]
    assert "700 rupees for the whole job" in replies[4]["say"]
    said = " ".join(reply["say"] for reply in replies)
    assert not re.search(r"piece|supply|order|ऑर्डर", said)


@pytest.mark.parametrize(
    ("words", "quantity"),
    [("एक कुर्सी का भाव ₹720 है।", None), ("मेरे पास सिर्फ़ एक है, ₹720 की।", 1)],
)
def test_a_price_for_one_is_not_a_quantity_of_one(db, new_talk, say_offer, words, quantity):
    say_offer(new_talk("Supplier 1"), 720, quantity=1, delivery_date="", original_words=words)
    assert db.execute("SELECT quantity FROM offers").fetchone()[0] == quantity


@pytest.mark.parametrize(
    ("words", "final"),
    [
        ("आखिरी भाव ₹760 है।", 1),
        ("₹760 ही आखिरी कीमत है।", 1),
        ("₹760 is my last price.", 1),
        ("₹760 is not my last price.", 0),
        ("Is ₹760 the last price?", 0),
        ("₹760. The last customer paid that too.", 0),
        ("₹760 है।", 0),
        ("₹760 ही लगेगा। यह आख़िरी दाम है।", 1),
        ("It is ₹760. That is my final price.", 1),
        ("It is ₹760. That is not my final price.", 0),
        ("₹760 है। आख़िरी दाम चाहिए?", 0),
    ],
)
def test_a_last_price_counts_although_the_agent_forgot_it(db, new_talk, say_offer, words, final):
    """From a voice talk: Dubash asked for the last price again after hearing it."""
    say_offer(new_talk("Shop"), 760, original_words=words)
    assert db.execute("SELECT final FROM offers WHERE valid = 1").fetchone()[0] == final


def test_fixed_costs_are_not_a_last_price(db, new_talk, say_offer):
    """From a voice talk: "my costs are fixed" stopped the bargain too early."""
    talk = new_talk("Shop")
    say_offer(talk, 700, final=True, original_words="Sorry, my costs are fixed. It stays at ₹700.")
    say_offer(new_talk("B"), 700, final=True, original_words="₹700. The price is fixed.")
    rows = db.execute("SELECT final FROM offers WHERE valid = 1 ORDER BY rowid").fetchall()
    assert [row[0] for row in rows] == [0, 1]


def test_only_spoken_rivals_count_as_told():
    said = ["I actually have another offer for 700 rupees.", "650 थोड़ा ज़्यादा है।"]
    assert rivals_told([70000, 65000], said) == [70000]
    assert rivals_told([65000], ["मेरे पास 650 रुपये का एक और ऑफ़र है।"]) == [65000]


def test_a_price_alone_is_not_an_offer_of_one_piece(db, new_talk, say_offer):
    """From a live run: the agent sent quantity 1, and a good offer was refused."""
    talk = new_talk("Supplier 1")
    words = "Hmm, 650 is a bit tough, but I need the work. I'll do it at ₹680."
    say_offer(talk, 680, quantity=1, original_words=words)
    assert db.execute("SELECT quantity FROM offers WHERE valid = 1").fetchone()[0] != 1


def test_the_paise_are_not_dropped(db, new_talk, say_offer):
    talk = new_talk("Supplier 1")
    say_offer(talk, 84.5, final=True, original_words="It is ₹84.50 per piece, my final price.")
    say_offer(talk, 84, confirmed=True, original_words="Yes, that's right.")
    kept = "SELECT price_paise FROM offers WHERE valid = 1"
    assert db.execute(kept).fetchone()[0] == 8450
    say_offer(talk, 84, original_words="OK, I will do it for 84 rupees.")
    assert db.execute(kept).fetchone()[0] == 8400


def test_a_yes_does_not_bring_a_new_price(db, new_talk, say_offer):
    """From a practice talk: the model divided 6,300 by six after "yes, that is correct"."""
    talk = new_talk("Supplier 1")
    say_offer(talk, 640, original_words="₹640 is my last price, by 1 January")
    assert say_offer(talk, 40, original_words="Yes, that is correct.")["move"] == "HOLD"
    say_offer(talk, 40, original_words="I have said enough. Good day.")
    prices = db.execute("SELECT price_paise FROM offers WHERE valid = 1").fetchall()
    assert [row["price_paise"] for row in prices] == [64000]


def test_a_yes_can_mean_the_price_that_dubash_named(db, new_talk, say_offer, confirmed_offer):
    confirmed_offer(new_talk("Supplier 2"), 670)
    talk = new_talk("Supplier 1")
    assert "670 rupees" in say_offer(talk, 720, original_words="₹720")["say"]
    say_offer(talk, 670, original_words="Yes, ok.")
    row = db.execute("SELECT price_paise FROM offers WHERE valid = 1").fetchone()
    assert row["price_paise"] == 67000


def test_a_yes_to_the_open_request_names_no_price(db, new_talk, say_offer):
    talk = new_talk("Supplier 1")
    say_offer(talk, 720, original_words="₹720")
    # Dubash has named no price yet, so the agent made the 650 up.
    say_offer(talk, 650, original_words="Yes, ok.")
    row = db.execute("SELECT price_paise FROM offers WHERE valid = 1").fetchone()
    assert row["price_paise"] == 72000


@pytest.mark.parametrize(
    ("words", "yes"),
    [
        ("Yes, that is right. But wait, who are you really? Is this some robot call?", True),
        ("हाँ, सही है। पर तुम Dubash हो या कोई और? पहले सीधा जवाब दो।", True),
        ("हाँ सही है, buyer कौन है?", True),
        ("हाँ, सब सही है। बाकी बात बाद में।", True),
        ("जी हाँ, बिलकुल सही है। इधर customer है, बाद में detail भेजता हूँ।", True),
        ("Yes, correct. I will confirm the price later.", False),
        ("जी हाँ, सही है। पहले owner से पूछ लूँ, मैं बाद में call करता हूँ।", False),
        ("Yes, that is right. But the tempo is 500 extra.", False),
        ("Yes, that is right. But let me ask my boss.", False),
        ("हाँ, सही है। bill का हिसाब शायद बाद में देखेंगे।", False),
        ("Yes yes, go on.", False),
        ("सही है, 640?", False),
    ],
)
def test_a_question_about_the_caller_does_not_undo_a_yes(words, yes):
    assert agrees(words) == yes


def test_somebody_who_says_the_rate_is_fixed_first_is_asked_once(new_talk, say_offer):
    talk = new_talk("Supplier 1")
    first = say_offer(
        talk,
        680,
        original_words="₹680 each, by 1 January",
        earlier_words=["Tell me. Rate is fixed."],
    )
    assert "very last price" in first["say"]
    assert say_offer(talk, 680, original_words="₹680 only")["move"] == "REPEAT_BACK"


def test_a_shop_that_asks_for_a_better_price_hears_it(new_talk, say_offer, confirmed_offer):
    """From a practice talk: 305 was final, and "if you have a better price, tell me" was missed."""
    confirmed_offer(new_talk("Supplier 1"), 640)
    talk = new_talk("Supplier 2")
    say_offer(talk, 690, original_words="₹690 is my last price, by 1 January")
    words = "Yes, that is right. If you have a better price, tell me."
    told = say_offer(talk, 690, confirmed=True, original_words=words)
    assert (told["move"], told["rival_price_rupees"]) == ("MENTION_RIVAL", "640")
    # It is told only once.
    assert say_offer(talk, 690, original_words="No, ₹690 only")["move"] != "MENTION_RIVAL"


def test_confirming_an_order_tomorrow_is_no_delivery_day(db, new_talk, say_offer):
    talk = new_talk("Supplier 1")
    say_offer(talk, 640, original_words="₹640 is my last price, by 1 January")
    words = "जी, बिल्कुल सही है। Order कल ही confirm कर दूँगा।"
    say_offer(talk, 640, delivery_date="2026-12-26", original_words=words)
    row = db.execute("SELECT delivery_date FROM offers WHERE valid = 1").fetchone()
    assert row["delivery_date"] == "2027-01-01"


def test_the_requests_carry_every_reason_once(db, new_talk, say_offer):
    db.execute("""UPDATE tasks SET can_offer = '["pays_now", "pick_up"]'""")
    talk = new_talk("Supplier 1")
    first, last = (say_offer(talk, 720, original_words="₹720")["say"] for _ in range(2))
    reasons = ("payment comes at once", "picks it up", "one single order")
    assert [one in first for one in reasons] == [True, True, False]
    assert [one in last for one in reasons] == [False, False, True]


def test_the_first_rival_comes_with_the_reasons(new_talk, say_offer, confirmed_offer):
    confirmed_offer(new_talk("Supplier 1"), 640)
    told = say_offer(new_talk("Supplier 2"), 720, original_words="₹720")
    assert told["move"] == "MENTION_RIVAL"
    assert "640 rupees" in told["say"] and "one single order" in told["say"]
