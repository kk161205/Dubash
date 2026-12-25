"""U3 and U4, and one whole negotiation with three suppliers."""

import json

import pytest
from conftest import LIMIT_PAISE

from dubash.desk.brief import LimitInText, build_brief
from dubash.desk.offers import best_offers


def test_worked_example(db, task, new_talk, say_offer, confirmed_offer):
    one, two, three = (new_talk(f"Supplier {n}") for n in (1, 2, 3))

    assert confirmed_offer(one, 720)["move"] == "ASK_LOWER"
    assert confirmed_offer(one, 680)["move"] == "ASK_LOWER"
    assert say_offer(one, 680, confirmed=True, final=True)["move"] == "HOLD"

    told = confirmed_offer(two, 740)
    assert (told["move"], told["rival_price_rupees"]) == ("MENTION_RIVAL", "680")
    assert "Supplier 1" not in json.dumps(told)
    assert confirmed_offer(two, 650)["move"] == "ASK_LOWER"
    assert say_offer(two, 650, confirmed=True, final=True)["move"] == "HOLD"

    assert confirmed_offer(three, 800)["rival_price_rupees"] == "650"
    assert confirmed_offer(three, 760)["move"] == "ASK_LOWER"
    assert say_offer(three, 760, confirmed=True, final=True)["move"] == "DECLINE"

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
        "ठीक है, सोचकर बताता हूँ।",
        "Yes, but by 2 January.",
        "Is that right?",
        "Nahi ji, do sau piece hain. Haan, yeh sahi hai.",
        None,
    ],
)
def test_repeating_the_price_is_not_a_yes(db, new_talk, say_offer, words):
    """From a real test: the agent claimed a yes and a last price that nobody had said."""
    talk = new_talk("Supplier 1")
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
    say_offer(talk, 680)
    assert say_offer(talk, 680, confirmed=True, original_words=words)["move"] == "ASK_LOWER"


def test_without_a_yes_dubash_stops_asking(db, task, new_talk, say_offer):
    talk = new_talk("Supplier 1")
    moves = [say_offer(talk, 680, original_words="Hmm")["move"] for _ in range(4)]
    assert moves == ["REPEAT_BACK"] * 3 + ["HOLD"]
    assert best_offers(db, task) == []


def test_the_words_of_the_yes_are_kept(db, new_talk, say_offer, confirmed_offer):
    talk = new_talk("Supplier 1")
    confirmed_offer(talk, 720)
    say_offer(talk, 720, original_words="I cannot go lower.")
    assert db.execute("SELECT original_words FROM offers").fetchone()[0].startswith("Yes")


def test_known_terms_are_kept_and_the_real_price_wins(db, new_talk, say_offer):
    talk = new_talk("Supplier 1")
    say_offer(talk, 72000, original_words="₹720 लगेगा")
    said = "50 pieces for 680 rupees"
    reply = say_offer(talk, 0, quantity=0, delivery_date="", original_words=said)
    assert reply["move"] == "REPEAT_BACK" and "680 rupees" in reply["say"]
    assert "1 January 2027" in reply["say"]
    prices = [row[0] for row in db.execute("SELECT price_paise FROM offers ORDER BY rowid")]
    assert prices == [72000, 68000]


def test_changed_price_must_be_confirmed_again(db, task, new_talk, say_offer, confirmed_offer):
    talk = new_talk("Supplier 1")
    confirmed_offer(talk, 680)
    assert say_offer(talk, 690, confirmed=True)["move"] == "REPEAT_BACK"
    assert best_offers(db, task) == []


def test_a_supplier_who_never_says_final_is_asked_only_twice(new_talk, say_offer, confirmed_offer):
    talk = new_talk("Supplier 1")
    moves = [confirmed_offer(talk, 680)["move"]]
    moves += [say_offer(talk, 680, confirmed=True)["move"] for _ in range(2)]
    assert moves == ["ASK_LOWER", "ASK_LOWER", "HOLD"]


@pytest.mark.parametrize("problem", ["same", "unconfirmed", "withdrawn", "late", "too_few"])
def test_rival_that_must_not_be_mentioned(db, new_talk, say_offer, confirmed_offer, problem):
    other = new_talk("Supplier 1")
    if problem == "same":
        contact = db.execute("SELECT contact_id FROM conversations").fetchone()[0]
    if problem == "unconfirmed":
        say_offer(other, 600)
    else:
        extra = {"late": {"delivery_date": "2027-01-02"}, "too_few": {"quantity": 49}}
        confirmed_offer(other, 600, **extra.get(problem, {}))
    if problem == "withdrawn":
        db.execute("UPDATE offers SET valid = 0")
    talk = new_talk("Supplier 2")
    if problem == "same":
        db.execute("UPDATE conversations SET contact_id = ? WHERE id = ?", (contact, talk))
    assert confirmed_offer(talk, 740)["move"] == "ASK_LOWER"


def test_no_reply_or_brief_contains_the_limit(db, new_talk, api, confirmed_offer, say_offer):
    """The limit is 700 rupees. Nothing the agent can read may contain it."""
    seen = []
    first, second = new_talk("Supplier 1"), new_talk("Supplier 2")
    for conversation in (first, second):
        seen.append(build_brief(db, conversation).as_variables())
    seen.append(say_offer(first, None))
    seen.append(confirmed_offer(first, 750, quantity=10))
    seen.append(confirmed_offer(first, 690))
    seen.append(confirmed_offer(second, 760))
    seen += [say_offer(second, 760, confirmed=True) for _ in range(3)]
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
