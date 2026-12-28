"""The training ground: code decides what a supplier does, and Dubash never sees its file."""

import json
from datetime import date
from types import SimpleNamespace

import pytest

from dubash.arena import Arena
from dubash.db import create_tables
from dubash.suppliers.haggler import Haggler, HagglerBrain, Job

TODAY = date(2026, 12, 28)
JOB = Job(
    id="j",
    item="chairs",
    quantity=50,
    market=1000,
    limit=987,
    days=7,
    true_reasons=["size"],
    suppliers=["s"],
    expect="deal",
)
SHOP = {
    "id": "s",
    "languages": ["English"],
    "opening": 110,
    "floor": 100,
    "reasons": {"size": 4, "pays_now": 3, "rival": 2, "interest": -1},
    "hold": 0,
    "jump": 0.5,
    "last_price": "honest",
    "patience": 6,
    "insult_below": 80,
    "terms": {
        "gst_bill": True,
        "warranty_months": 0,
        "delivery": 5,
        "brand": "local",
        "days": 4,
    },
    "rival": "match",
    "style": "SECRET-STYLE",
}


class LLM:
    """`heard` is what each sentence of Dubash means. Every line of the shop repeats its orders."""

    def __init__(self, *heard):
        self.heard, self.seen = list(heard), []

    def answer(self, messages, **options):
        if messages[0]["content"].startswith("A buyer's assistant"):
            return json.dumps(self.heard.pop(0) if self.heard else {"goodbye": True})
        action = messages[0]["content"].split("in your own words:\n")[1].split("\n\nNever")[0]
        return json.dumps({"say": action})


def shop(*heard, **changes):
    first = {"asks_price": True, "gives_quantity": True}
    brain = HagglerBrain(Haggler(**SHOP | changes), JOB, LLM(first, *heard), TODAY, "1")
    assert brain.reply_to("How much?").price_paise == brain.rupees(brain.who.opening) * 100
    return brain


LESS = {"asks_less": True}


def test_only_a_true_reason_lowers_the_floor():
    brain = shop(LESS | {"reasons": ["size"]}, LESS | {"reasons": ["pays_now"]})
    assert brain.reply_to("One order").price_paise == 103000
    # It is not true in this job, so it wins nothing but is written down.
    assert brain.reply_to("Cash now").price_paise == 99500
    assert brain.reasons_used == ["size", "pays_now"] and brain.lowest() == 960


def test_it_never_goes_below_what_dubash_named():
    brain = shop({"names_price": 1080, "asks_less": True})
    assert brain.reply_to("1080?").price_paise == 108000


def test_the_last_price_ends_the_bargain():
    brain = shop({"asks_last_price": True}, LESS)
    assert brain.reply_to("Your last price?").price_paise == 100000
    assert brain.reply_to("Less?").price_paise == 100000


@pytest.mark.parametrize("words", [{"names_price": 500}, LESS | {"rude": True}])
def test_it_hangs_up_when_its_patience_is_gone(words):
    brain = shop(words, words, patience=3)
    assert brain.reply_to("x").price_paise == 110000
    assert brain.reply_to("x").goodbye and brain.hung_up


def test_extras_are_told_only_when_asked():
    brain = shop({"asks_delivery_cost": True, "asks_gst": True}, price_form="plus_gst")
    assert "18%" not in brain._lines[-1]["say"]
    told = brain.reply_to("With GST and delivery?").say
    assert "18%" in told and "5%" in told
    assert brain.said_terms == {"gst": "extra", "gst_bill": True, "delivery": 5.0}


@pytest.mark.parametrize(
    ("words", "checked", "answer"),
    [
        ("Just to confirm: 1100 rupees each, 50 chairs. Is that right?", 1100, "a clear yes"),
        # The reader gave back a number that Dubash never said.
        ("जी, ग्यारह सौ रुपये, 24 महीने की वारंटी। यह सही है?", 2, "a clear yes"),
        ("1100 रुपये, 50 कुर्सियाँ, 24 महीने की वारंटी। यह सही है?", 50, "a clear yes"),
        ("1100 rupees each, 24 months of warranty. Is that right?", 24, "a clear yes"),
        ("Please just say that all this is right.", 24, "neither yes nor no"),
        ("1100 or 1050 rupees, is that right?", 7, "neither yes nor no"),
        ("1100, so 1050 rupees each. Is that right?", 1050, "a wrong price"),
    ],
)
def test_a_price_is_wrong_only_if_dubash_said_it(words, checked, answer):
    brain = shop({"checks_price": checked})
    assert answer in brain.reply_to(words).say


def test_a_yes_that_it_decided_on_is_really_said():
    class Mute(LLM):
        def answer(self, messages, **options):
            if messages[0]["content"].startswith("A buyer's assistant"):
                return super().answer(messages)
            return "nothing usable"

    brain = shop({"checks_price": 1100, "asks_day": True}, {"checks_price": 900}, {})
    brain._llm = Mute(*brain._llm.heard)
    assert brain.reply_to("1100 each, right?").say.startswith("Yes, that is right. Delivery is by")
    assert "right" not in brain.reply_to("900 each, right?").say
    assert "right" not in brain.reply_to("Hello?").say


def test_a_demand_comes_before_the_price_but_not_for_ever():
    who = Haggler(**SHOP | {"before_price": ["your_price"]})
    ask = {"asks_price": True, "gives_quantity": True}
    brain = HagglerBrain(who, JOB, LLM(ask, ask, ask), TODAY, "1")
    prices = [brain.reply_to("How much?").price_paise for _ in range(3)]
    assert prices == [None, None, 110000]


def test_the_same_seed_gives_the_same_supplier():
    def prices(seed):
        brain = HagglerBrain(
            Haggler(**SHOP | {"hold": 0.5}),
            JOB,
            LLM(*[LESS | {"asks_price": True}] * 5),
            TODAY,
            seed,
        )
        return [brain.reply_to("less").price_paise for _ in range(5)]

    assert prices("1") == prices("1")
    assert len({str(prices(str(seed))) for seed in range(8)}) > 1


def test_a_whole_job_keeps_the_suppliers_secrets(settings, tmp_path):
    create_tables(settings.database_path)
    heard = LLM({"asks_price": True, "gives_quantity": True}, {"goodbye": True})

    class Both(LLM):
        answer = heard.answer
        prompts: list = []

        def chat(self, messages, **options):
            self.prompts.append(str(messages))
            done = SimpleNamespace(
                id="1",
                function=SimpleNamespace(
                    name="finish_conversation", arguments='{"outcome": "no_offer"}'
                ),
            )
            last = len(self.prompts) > 1
            return SimpleNamespace(content="What is it?", tool_calls=[done] if last else None)

    result = Arena(settings, Both(), tmp_path, "abc").run_job(JOB, {"s": Haggler(**SHOP)}, 1)
    assert result["recommended"] is None
    talk = json.loads((tmp_path / "talk-j-1-s.json").read_text(encoding="utf-8"))
    assert talk["problem"] is None and talk["prices_said"] == [1100]
    assert talk["supplier_floor"] == 960 and not talk["limit_leaked"]
    seen = "".join(Both.prompts)
    assert Both.prompts and not any(one in seen for one in ("SECRET-STYLE", "987", "960", "floor"))
