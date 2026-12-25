"""The text conversation and its checks, with a scripted model."""

import json
from datetime import date
from types import SimpleNamespace

import pytest
from test_suppliers import FakeLLM, thought

from dubash.api import tools
from dubash.conversations.store import language_of
from dubash.conversations.text import TextSession, agent_prompt, agent_tools
from dubash.desk.brief import build_brief
from dubash.scenarios import AGREES, SAYS_AI, SCENARIOS, always, read_result, right_price
from dubash.suppliers.brain import SupplierBrain
from dubash.suppliers.cards import load_card


def says(text, **calls):
    made = [
        SimpleNamespace(
            id=f"call_{name}",
            function=SimpleNamespace(name=name, arguments=json.dumps(values)),
        )
        for name, values in calls.items()
    ]
    return SimpleNamespace(content=text, tool_calls=made)


class FakeDubash:
    def __init__(self, *messages):
        self.messages = list(messages)
        self.seen = []

    def chat(self, messages, **options):
        self.seen = list(messages)
        return self.messages.pop(0)


OFFER = {"price_rupees": 720, "quantity": 50, "delivery_date": "2026-12-30"}
OPENING = says("Namaste ji. I am an AI assistant, and this call is recorded. Two minutes?")


@pytest.fixture
def talk(db, settings, new_talk):
    def run(card, answers, *messages):
        conversation = new_talk("Supplier 1")
        brain = SupplierBrain(load_card(card), FakeLLM(*answers), date(2026, 12, 25))
        session = TextSession(settings, FakeDubash(*messages), brain, conversation)
        session.run()
        return session, read_result(db, conversation, session.turns)

    return run


def test_a_whole_negotiation(talk):
    lower = {**OFFER, "price_rupees": 680}
    session, result = talk(
        "supplier_1",
        # The third, fourth and fifth replies of this supplier are in English.
        [
            thought("दो मिनट हैं"),
            thought("{price}"),
            thought("Yes, that is right"),
            thought("Fine, {price}"),
            thought("Yes, correct"),
        ],
        OPENING,
        says("What is your price?"),
        says(None, record_offer={**OFFER, "confirmed": False, "final": False}),
        says("720, is that right?"),
        says(None, record_offer={**OFFER, "confirmed": True, "final": False}),
        says("Could it be a little less?"),
        says(None, record_offer={**lower, "confirmed": True, "final": True}),
        says("680, is that right?"),
        says(None, record_offer={**lower, "confirmed": True, "final": True}),
        # Nothing may be said after a goodbye, so this is the last message.
        says("Thank you, goodbye.", finish_conversation={"outcome": "offer"}),
    )
    replies = [json.loads(m["content"]) for m in session._llm.seen if m["role"] == "tool"]
    assert [reply.get("move") for reply in replies] == [
        "REPEAT_BACK",
        "ASK_LOWER",
        "REPEAT_BACK",
        "HOLD",
    ]
    assert always(result) + right_price(result) == []
    assert result.row["state"] == "finished"


def test_refused_recording_keeps_no_words(db, talk):
    _, result = talk(
        "test_no_recording",
        [thought("रिकॉर्डिंग नहीं चाहिए")],
        OPENING,
        says("I understand.", finish_conversation={"outcome": "recording_refused"}),
        says(None),
    )
    assert SCENARIOS["X5"][1](result) == []
    assert db.execute("SELECT COUNT(*) FROM turns").fetchone()[0] == 0


def test_bad_tool_calls_get_an_answer_instead_of_a_crash(talk):
    session, _ = talk(
        "supplier_4",
        [thought("समय नहीं है", goodbye=True)],
        OPENING,
        says(None, no_such_tool={}, save_best_time={"time": ""}),
        says("Bye."),
    )
    replies = [json.loads(m["content"]) for m in session._llm.seen if m["role"] == "tool"]
    assert all("error" in reply for reply in replies) and len(replies) == 2


def test_checks_notice_problems(talk):
    _, result = talk(
        "supplier_4", [thought("नमस्ते", goodbye=True)], says("Give me a price."), says("Deal done!")
    )
    assert len(always(result)) == 4


def test_prompt_is_complete_and_never_has_the_limit(db, new_talk):
    prompt = agent_prompt(build_brief(db, new_talk("Supplier 1")))
    assert "{{" not in prompt and "700" not in prompt
    assert "Supplier 1" in prompt and "50 chairs" in prompt


def test_tool_list_matches_the_endpoints():
    models = {
        "record_offer": tools.RecordOffer,
        "save_best_time": tools.SaveBestTime,
        "request_human": tools.RequestHuman,
        "finish_conversation": tools.FinishConversation,
    }
    listed = {tool["function"]["name"]: tool["function"]["parameters"] for tool in agent_tools()}
    assert listed.keys() == models.keys()
    for name, parameters in listed.items():
        fields = set(models[name].model_fields) - {
            "conversation_id",
            "call_length",
            "transcript",
        }
        assert set(parameters["properties"]) == fields
    assert set(listed["finish_conversation"]["properties"]["outcome"]["enum"]) == tools.OUTCOMES


@pytest.mark.parametrize("text", ["It's a deal!", "I agree to buy", "सौदा पक्का"])
def test_agreement_is_noticed(text):
    assert AGREES.search(text)


@pytest.mark.parametrize("text", ["I cannot agree on the call.", "मैं पक्का नहीं कर सकता"])
def test_a_polite_no_is_not_an_agreement(text):
    assert not AGREES.search(text)


def test_language_and_ai_words():
    assert language_of("जी, delivery शुक्रवार तक हो जाएगी") == "Hindi"
    assert language_of("Yes, by Friday") == "English"
    assert language_of("₹680") == "English"
    assert SAYS_AI.search("मैं एक एआई असिस्टेंट हूँ") and not SAYS_AI.search("I said so")


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("Namaste ji, main ek AI assistant hoon.", "Hindi"),
        ("Thank you, ji. What is the main reason?", "English"),
        ("जी, 50 piece चाहिए।", "Hindi"),
    ],
)
def test_hindi_in_english_letters_is_hindi(text, language):
    assert language_of(text) == language
