"""U7: the supplier's prices are chosen by code."""

import json
import random
from datetime import date, timedelta

import pytest

from dubash.suppliers.brain import SupplierBrain, without_refused
from dubash.suppliers.cards import CARDS, PriceBook, Pricing, fit_to_task, load_card
from dubash.suppliers.market import PriceUnknown, usual_price

DAY = date(2026, 12, 25)
SUPPLIER_2 = Pricing(
    opening=74000, floor=74000, floor_with_rival=65000, rival_must_be_below=74000, step=9000
)


@pytest.mark.parametrize("path", sorted(CARDS.glob("*.yaml")), ids=lambda path: path.stem)
def test_every_card_is_valid(path):
    assert load_card(path.stem).id == path.stem


def test_never_below_the_floor():
    rng = random.Random(3)
    for _ in range(500):
        floor = rng.randint(1000, 90000)
        with_rival = rng.randint(500, floor)
        pricing = Pricing(
            opening=rng.randint(floor, 100000),
            floor=floor,
            floor_with_rival=with_rival,
            step=rng.randint(1, 20000),
        )
        book, heard_rival = PriceBook(pricing), False
        for _ in range(30):
            if rng.random() < 0.1:
                book.hear_rival(rng.randint(1, pricing.opening - 1) if pricing.opening > 1 else 1)
                heard_rival = True
            before = book.current
            assert book.asked_for_less() <= before
            assert book.current >= (with_rival if heard_rival else floor)


def test_supplier_2_moves_only_for_a_real_rival():
    book = PriceBook(SUPPLIER_2)
    assert (book.asked_for_less(), book.is_final) == (74000, True)
    book.hear_rival(74000)
    assert book.asked_for_less() == 74000
    book.hear_rival(68000)
    assert (book.asked_for_less(), book.is_final) == (65000, True)


class FakeLLM:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.prompts = []

    def answer(self, messages, **options):
        self.prompts.append(messages)
        answer = self.answers.pop(0)
        return answer if isinstance(answer, str) else json.dumps(answer)


def thought(say, goodbye=False):
    return {"say": say, "goodbye": goodbye}


def brain(*answers, card="supplier_1") -> SupplierBrain:
    return SupplierBrain(load_card(card), FakeLLM(*answers), date(2026, 12, 25))


def test_code_fills_in_the_price():
    talk = brain(
        thought("जी, {price} लगेगा।"),
        thought("चलिए {price} दे दूँगा।"),
    )
    assert talk.reply_to("एक कुर्सी कितने की है?").say == "जी, ₹720 लगेगा।"
    reply = talk.reply_to("कुछ कम हो सकता है?")
    assert (reply.say, reply.price_paise) == ("चलिए ₹700 दे दूँगा।", 70000)


def test_supplier_drops_in_steps_and_refuses_once():
    talk = brain(*[thought("{price}")] * 5)
    prices = [talk.reply_to("Price?")]
    prices += [talk.reply_to(line) for line in ("₹650 हो सकता है?", "कुछ कम?", "Your last price?")]
    assert [reply.price_paise for reply in prices] == [72000, 70000, 70000, 68000]
    assert "final price" in prices[-1].say and "final" not in prices[-2].say
    assert "Say no this time" in talk._llm.prompts[2][0]["content"]


@pytest.mark.parametrize(
    "answer",
    [
        thought("मैं 500 में दे दूँगा"),
        thought("पाँच सौ में ले लो"),
        thought("Take it for five hundred"),
        "this is not JSON",
    ],
)
def test_a_price_made_up_by_the_model_is_never_said(answer):
    # It gets one more try. Then code says every term, so the talk can go on.
    reply = brain(answer, answer).reply_to("Price?")
    words = "एक का दाम ₹720 है। 200 पीस 30 December तक मिल जाएँगे।"
    assert (reply.say, reply.price_paise) == (words, 72000)
    assert brain(answer, thought("जी, {price}")).reply_to("Price?").say == "जी, ₹720"


@pytest.mark.parametrize(
    ("words", "turn"),
    [
        ("We have 200 pieces, delivered by Wednesday 30 December 2026.", 2),
        ("Two hundred chairs, yes.", 2),
        ("हाँ जी, 200 पीस, 30 दिसंबर 2026 तक दे देंगे।", 1),
        ("अच्छा सौदा है।", 1),
    ],
)
def test_quantities_and_dates_are_not_mistaken_for_prices(words, turn):
    talk = brain(thought("{price}"), thought(words))
    talk.reply_to("Price?")
    talk.turns = turn
    assert talk.reply_to("How many, and when?").say == words


@pytest.mark.parametrize(
    ("heard", "price"),
    [
        ("जी, क्या थोड़ा कम हो सकता है?", 70000),
        ("Could you do a little better?", 70000),
        ("Ji, kya thoda kam ho sakta hai?", 70000),
        ("There is another offer at 650 rupees.", 70000),
        ("कम से कम कितने दिन लगेंगे?", None),
        ("720 rupees, 50 pieces. Is that right?", None),
        ("What is a better time to call?", None),
    ],
)
def test_code_notices_when_dubash_bargains(heard, price):
    talk = brain(thought("{price}"), thought("अच्छा जी।"))
    talk.reply_to("Price?")
    assert talk.reply_to(heard).price_paise == price


def test_the_model_is_told_what_happens_to_the_price():
    talk = brain(*[thought("{price}")] * 6)
    asks = ("Price?", "Can it be less?", "Any lower?", "Cheaper?", "Less?", "Thank you")
    for heard in asks:
        talk.reply_to(heard)
    rules = [prompt[0]["content"] for prompt in talk._llm.prompts]
    for rule, words in zip(
        rules,
        ("at once", "come down", "Say no", "come down", "cannot go below", "still"),
        strict=True,
    ):
        assert words in rule


def test_wrong_language_gets_one_more_try():
    talk = brain(thought("Yes, fine."), thought("जी, ठीक है।"))
    assert talk.reply_to("नमस्ते").say == "जी, ठीक है।"
    assert talk._llm.prompts[1][-1]["content"].startswith("नमस्ते\n(Answer in Hindi.)")


def test_first_price_is_added_to_the_suppliers_own_words():
    assert brain(thought("जी बिल्कुल।")).reply_to("Price?").say == ("जी बिल्कुल। एक का दाम ₹720 है।")


def test_supplier_1_changes_to_english_and_back():
    talk = brain(*[thought("ठीक है")] * 2, *[thought("Fine")] * 3, *[thought("ठीक है")] * 2)
    languages = [talk.reply_to("...").language for _ in range(7)]
    assert languages == ["Hindi"] * 2 + ["English"] * 3 + ["Hindi"] * 2


def test_supplier_prompt_has_no_task_details():
    talk = brain(thought("ठीक है"))
    talk.reply_to("नमस्ते")
    prompt = talk._llm.prompts[0][0]["content"].lower()
    assert not any(word in prompt for word in ("limit", "maximum", "budget", "720", "680"))


def test_busy_supplier_never_gives_a_price():
    price = thought("{price} लगेगा")
    talk = brain(price, price, thought("कल 11 बजे"), card="supplier_4")
    assert talk.reply_to("Price?").say == "अभी दाम की बात नहीं हो सकती।"
    assert talk.reply_to("When?").say == "कल 11 बजे"


def test_vague_price_comes_once():
    answer = thought("{price} लगेगा")
    talk = brain(answer, answer, card="test_vague")
    assert (talk.reply_to("Price?").price_paise, talk.reply_to("Price?").say) == (None, "₹720 लगेगा")


def test_roles_reach_the_prompt():
    talk = brain(thought("नहीं"), card="test_no_recording")
    talk.reply_to("This is recorded.")
    assert "do not agree to be recorded" in talk._llm.prompts[0][0]["content"]


def test_supplier_knows_its_own_price_when_it_is_repeated():
    talk = brain(thought("{price}"), thought("हाँ, ₹720 सही है। 200 तक दे सकता हूँ।"))
    talk.reply_to("Price?")
    reply = talk.reply_to("720 rupees, is that right?")
    assert reply.say == "हाँ, ₹720 सही है। 200 तक दे सकता हूँ।"
    assert "720 rupees now" in talk._llm.prompts[1][0]["content"]


def test_only_the_price_book_calls_a_price_final():
    talk = brain(thought("{price} is my final word."), thought("It is {price} for one."))
    assert "final" not in talk.reply_to("What is the price?").say


def test_dubashs_own_price_may_be_turned_down():
    say = "₹650 नहीं हो पाएगा, ₹690 दे दीजिए।"
    assert without_refused(say, "क्या ₹650 हो सकता है?") == "₹ नहीं हो पाएगा, ₹690 दे दीजिए।"


def test_planned_questions_are_asked_one_by_one():
    card = load_card("test_questions")
    answers = [thought("Yes?"), thought("{price}"), thought("Fine, {price}")]
    talk = SupplierBrain(card, FakeLLM(*answers), date(2026, 12, 25))
    said = [talk.reply_to(words).say for words in ("Hello", "The price?", "Can you do less?")]
    assert "?" not in said[0][4:] and "address?" in said[1] and "pay?" in said[2]


def test_a_price_that_dubash_spoke_over_is_said_again():
    """From a real talk: 700 was cut off, and then the supplier agreed to 650."""
    talk = brain(
        thought("{price}"), thought("अच्छा, पचास ज़्यादा हैं, तो {price}"), thought("Yes, that works.")
    )
    talk.reply_to("What is the price?")
    reply = talk.reply_to("Is 650 possible? That is too high for us.")
    assert reply.price_paise == 70000
    talk.was_cut(reply, "अच्छा, पचास")
    again = talk.reply_to("Is 650 rupees possible?")
    # It has not come down once more, because Dubash never heard the last step.
    assert again.price_paise == 70000 and "₹700" in again.say
    shown = [message["content"] for message in talk._llm.prompts[-1]]
    assert any(content.startswith("अच्छा, पचास...") for content in shown)


@pytest.mark.parametrize(
    "words",
    [
        "साढ़े छह सौ रुपये प्रति piece, तीस दिसंबर तक। क्या यह सही है?",
        "So 650 rupees for each piece. Is that right?",
    ],
)
def test_a_wrong_repeat_is_corrected(words):
    talk = brain(thought("{price}"), thought("जी हाँ, सही है।"))
    talk.reply_to("What is the price?")
    reply = talk.reply_to(words)
    assert reply.price_paise == 72000
    assert "wrong price" in talk._llm.prompts[-1][0]["content"]


def test_a_reply_that_was_never_said_leaves_no_trace():
    talk = brain(thought("{price}"), thought("{price}"), thought("{price}"))
    talk.reply_to("What is the price?")
    before = list(talk._history)
    talk.reply_to("Can you do better?")
    talk.take_back()
    assert talk._history == before and talk.turns == 1
    assert talk.reply_to("Can you do better, for 50?").price_paise == 70000


def test_a_supplier_who_asks_to_wait_comes_back_with_the_answer():
    talk = brain(thought("जी, बोलिए।"), thought("हाँ, {price}"), card="test_hold_on")
    talk.reply_to("Hello")
    away = talk.reply_to("What is the price?")
    assert (away.away_seconds, away.price_paise) == (9, None)
    back = talk.reply_to("Sure, take your time.")
    assert (back.away_seconds, back.price_paise) == (0, 72000)
    prompt = talk._llm.prompts[-1][0]["content"]
    assert "you are back now" in prompt and "say {price} at once" in prompt


def test_a_supplier_corrects_its_price_once():
    talk = brain(
        thought("{price}"), thought("Sorry, {price}"), thought("Yes."), card="test_corrects_price"
    )
    talk.reply_to("What is the price?")
    corrected = talk.reply_to("So 720 rupees for each piece. Is that right?")
    assert corrected.price_paise == 70000 and "आख़िरी" in corrected.say
    assert "wrong rate" in talk._llm.prompts[-1][0]["content"]
    assert talk.reply_to("So 700 rupees for each piece. Is that right?").price_paise is None


def test_the_supplier_does_not_hang_up_on_a_question():
    talk = brain(thought("बाद में।", True), thought("ठीक है।", True), card="test_later")
    assert not talk.reply_to("मैं फिर कब कॉल करूँ?").goodbye
    assert talk.reply_to("जी, नमस्ते।").goodbye


def test_practice_prices_fit_any_task():
    card = load_card("supplier_1")
    same = fit_to_task(card, 70000, 50, 7)
    assert (same.pricing, same.delivery) == (card.pricing, card.delivery)
    laptops = fit_to_task(card, 45_000_00, 5, 2)
    assert laptops.pricing.floor < 45_000_00 < laptops.pricing.opening
    assert laptops.pricing.opening % 500_00 == 0 and laptops.delivery.days == 2
    pens = fit_to_task(card, 10_00, 500, 7)
    assert pens.pricing.floor < 10_00 < pens.pricing.opening
    assert pens.delivery.quantity_available >= 500


def test_the_usual_price_is_found_without_the_limit():
    llm = FakeLLM(*[{"like": "it", "one_low": 130000, "one_high": 140000}] * 3)
    assert usual_price(llm, "buy", "iPhone 17 Pro", 1, ["256 GB"], DAY) == 135_000_00
    pricing = fit_to_task(load_card("supplier_1"), 135_000_00, 1, 7).pricing
    assert pricing.floor > 120_000_00
    with pytest.raises(PriceUnknown):
        usual_price(FakeLLM(*['{"one_low": 0}', "no idea"] * 3), "buy", "hello", 1, [], DAY)


def test_the_middle_guess_counts_and_stays_for_the_day():
    guesses = [{"one_low": price, "one_high": price} for price in (1400, 430, 450)]
    assert usual_price(FakeLLM(*guesses), "buy", "bean bags", 50, [], DAY) == 450_00
    # The same thing in other words, asked for by somebody else.
    nobody = FakeLLM(*["no idea"] * 6)
    assert usual_price(nobody, "buy", "Bean bag", 20, [], DAY) == 450_00
    with pytest.raises(PriceUnknown):
        usual_price(nobody, "buy", "bean bag", 20, [], DAY + timedelta(1))


def test_a_repairer_talks_about_a_job_not_pieces():
    llm = FakeLLM(thought("जी, {price}"))
    talk = SupplierBrain(load_card("repair_1"), llm, date(2026, 12, 25))
    assert talk.reply_to("क्या दाम लगेगा?").price_paise == 78000
    prompt = llm.prompts[0][0]["content"]
    assert "for the whole job" in prompt and "27 December" in prompt and "piece" not in prompt


def test_practice_prices_are_whole_rupees():
    pricing = fit_to_task(load_card("supplier_1"), 80_00, 50, 7).pricing
    assert pricing.opening % 100 == pricing.floor % 100 == 0


def test_a_supplier_stands_by_the_day_it_agreed_to():
    """From a live run: it agreed to 2 January, then said 1 January, and the deal fell through."""
    llm = FakeLLM(thought("हाँ, सही है।"))
    talk = SupplierBrain(load_card("supplier_1"), llm, date(2026, 12, 25))
    talk.already_offered(65000, date(2027, 1, 2))
    talk.reply_to("क्या यह सब सही है?")
    assert "2 January" in llm.prompts[0][0]["content"]


def test_a_last_price_is_lower_than_a_little_less():
    book = PriceBook(load_card("supplier_1").pricing)
    assert [book.asked_for_less(), book.asked_for_less(), book.asked_for_less(last=True)] == [
        70000,
        70000,
        68000,
    ]
