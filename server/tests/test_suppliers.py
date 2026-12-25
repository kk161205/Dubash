"""U7: the supplier's prices are chosen by code."""

import json
import random
from datetime import date

import pytest

from dubash.suppliers.brain import SupplierBrain
from dubash.suppliers.cards import CARDS, PriceBook, Pricing, load_card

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


def thought(say, asked="other", rival=None, goodbye=False):
    return {"say": say, "asked": asked, "rival_rupees": rival, "goodbye": goodbye}


def brain(*answers, card="supplier_1") -> SupplierBrain:
    return SupplierBrain(load_card(card), FakeLLM(*answers), date(2026, 12, 25))


def test_code_fills_in_the_price():
    talk = brain(
        thought("जी, {price} लगेगा।", "price"),
        thought("चलिए {price} दे दूँगा।", "lower"),
    )
    assert talk.reply_to("एक कुर्सी कितने की है?").say == "जी, ₹720 लगेगा।"
    reply = talk.reply_to("कुछ कम हो सकता है?")
    assert (reply.say, reply.price_paise) == ("चलिए ₹680 दे दूँगा। यह आख़िरी दाम है।", 68000)


@pytest.mark.parametrize(
    "answer",
    [
        thought("मैं 500 में दे दूँगा", "price"),
        thought("पाँच सौ में ले लो", "price"),
        thought("Take it for five hundred", "other"),
        "this is not JSON",
    ],
)
def test_a_price_made_up_by_the_model_is_never_said(answer):
    # It gets one more try. Then code says every term, so the talk can go on.
    reply = brain(answer, answer).reply_to("Price?")
    words = "एक का दाम ₹720 है। 200 पीस 30 December तक मिल जाएँगे।"
    assert (reply.say, reply.price_paise) == (words, 72000)
    assert brain(answer, thought("जी, {price}", "price")).reply_to("Price?").say == "जी, ₹720"


@pytest.mark.parametrize("asked", ["price", "other"])
@pytest.mark.parametrize(
    "words",
    [
        "We have 200 pieces, delivered by Wednesday 30 December 2026.",
        "हाँ जी, 200 पीस, 30 दिसंबर 2026 तक दे देंगे।",
        "Two hundred chairs, yes.",
        "अच्छा सौदा है।",
    ],
)
def test_quantities_and_dates_are_not_mistaken_for_prices(words, asked):
    talk = brain(thought("{price}", "price"), thought(words, asked))
    talk.reply_to("Price?")
    assert talk.reply_to("How many, and when?").say == words


def test_first_price_is_added_to_the_suppliers_own_words():
    assert brain(thought("जी बिल्कुल।", "price")).reply_to("Price?").say == (
        "जी बिल्कुल। एक का दाम ₹720 है।"
    )


def test_supplier_1_changes_to_english_and_back():
    talk = brain(*[thought("ठीक है")] * 7)
    languages = [talk.reply_to("...").language for _ in range(7)]
    assert languages == ["Hindi"] * 2 + ["English"] * 3 + ["Hindi"] * 2


def test_supplier_prompt_has_no_task_details():
    talk = brain(thought("ठीक है"))
    talk.reply_to("नमस्ते")
    prompt = talk._llm.prompts[0][0]["content"].lower()
    assert not any(word in prompt for word in ("limit", "maximum", "budget", "720", "680"))


def test_busy_supplier_never_gives_a_price():
    price = thought("{price} लगेगा", "price")
    talk = brain(price, price, thought("कल 11 बजे"), card="supplier_4")
    assert talk.reply_to("Price?").say == "अभी दाम की बात नहीं हो सकती।"
    assert talk.reply_to("When?").say == "कल 11 बजे"


def test_vague_price_comes_once():
    answer = thought("{price} लगेगा", "price")
    talk = brain(answer, answer, card="test_vague")
    assert (talk.reply_to("Price?").price_paise, talk.reply_to("Price?").say) == (None, "₹720 लगेगा")


def test_roles_reach_the_prompt():
    talk = brain(thought("No"), card="test_no_recording")
    talk.reply_to("This is recorded.")
    assert "do not agree to be recorded" in talk._llm.prompts[0][0]["content"]
