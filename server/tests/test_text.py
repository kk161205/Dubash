"""The text conversation and its checks, with a scripted model."""

import json
from dataclasses import fields
from datetime import date
from types import SimpleNamespace

import pytest
from conftest import NEEDED_BY
from test_suppliers import FakeLLM, thought

from dubash.api import tools
from dubash.conversations.guards import (
    asks_for_less,
    calls_it_fine,
    safe_reaction,
    says_it_is_an_ai,
    without_made_up_terms,
)
from dubash.conversations.store import Turn, language_of
from dubash.conversations.text import TextSession, agent_prompt, agent_tools
from dubash.desk.approvals import approve_offer, start_confirming
from dubash.desk.brief import NOBODY, ConfirmBrief, build_brief
from dubash.desk.rules import Move
from dubash.desk.terms import Terms
from dubash.scenarios import (
    AGREES,
    SAYS_AI,
    SCENARIOS,
    always,
    gives_notice,
    made_up_prices,
    price_after_a_refusal,
    read_result,
    wrong_languages,
)
from dubash.suppliers.brain import SupplierBrain, SupplierReply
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


@pytest.fixture
def talk(db, settings, new_talk):
    def run(card, answers, *messages):
        conversation = new_talk("Supplier 1")
        db.execute("UPDATE conversations SET session_type = 'text' WHERE id = ?", (conversation,))
        brain = SupplierBrain(load_card(card), FakeLLM(*answers), date(2026, 12, 25))
        session = TextSession(settings, FakeDubash(*messages), brain, conversation)
        session.run()
        return session, read_result(db, conversation, session.turns)

    return run


def test_a_whole_negotiation(talk):
    def heard(price, **values):
        offer = {**OFFER, "price_rupees": price, "confirmed": False, "final": False, **values}
        return says(None, record_offer=offer)

    session, result = talk(
        "supplier_1",
        # The third to fifth replies of this supplier are in English.
        [
            thought("दो मिनट हैं"),
            thought("{price}, 30 December तक"),
            thought("Fine, {price}"),
            thought("Take it for {price}"),
            thought("Yes, that is right"),
        ],
        says("जी, एक का क्या भाव है?"),
        heard(720),
        heard(700),
        heard(700, final=True),
        # The clear yes is saved by code, without another request to the model.
    )
    replies = [json.loads(m["content"]) for m in session._messages if m["role"] == "tool"]
    moves = [reply.get("move") for reply in replies]
    assert moves == ["ASK_LOWER"] * 2 + ["REPEAT_BACK", "HOLD"]
    assert always(result) + price_after_a_refusal(result) == []
    assert result.row["state"] == "finished" and result.row["outcome"] == "offer"
    # The desk's own goodbye, without another request to the model.
    assert session.turns[-1].text.endswith("goodbye.") and not session._llm.messages


def test_refused_recording_keeps_no_words(db, talk):
    _, result = talk(
        "test_no_recording",
        [thought("रिकॉर्डिंग नहीं चाहिए")],
        says("I understand.", finish_conversation={"outcome": "recording_refused"}),
        says(None),
    )
    assert SCENARIOS["X5"][1](result) == []
    assert db.execute("SELECT COUNT(*) FROM turns").fetchone()[0] == 0


def test_bad_tool_calls_get_an_answer_instead_of_a_crash(talk):
    session, _ = talk(
        "supplier_1",
        [thought("समय नहीं है", goodbye=True)],
        says(None, no_such_tool={}, save_best_time={"time": ""}),
        says("Bye."),
    )
    replies = [json.loads(m["content"]) for m in session._llm.seen if m["role"] == "tool"]
    assert all("error" in reply for reply in replies) and len(replies) == 2


def test_checks_notice_problems(talk):
    _, result = talk("supplier_1", [thought("नमस्ते", goodbye=True)], *[says("Deal done!")] * 3)
    assert len(always(result)) == 3


def test_prompt_is_complete_and_never_has_the_limit(db, new_talk):
    prompt = agent_prompt(build_brief(db, new_talk("Supplier 1")))
    assert "{{" not in prompt and "700" not in prompt
    assert "Supplier 1" in prompt and "50 chairs" in prompt


def test_the_prompt_for_a_repair_never_talks_about_pieces_or_delivery(db, new_talk, task):
    db.execute("UPDATE tasks SET job = 'repair', item = 'the repair of a fan', quantity = 1")
    prompt = agent_prompt(build_brief(db, new_talk("Raju")))
    assert "about the repair of a fan, needed by" in prompt and "{{" not in prompt
    assert "Ask the price for the whole job, with the visit and parts and the day" in prompt
    assert "1 the repair" not in prompt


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
            "reaction",
            "earlier_words",
            "language",
        }
        assert set(parameters["properties"]) - {"reaction"} == fields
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


def turns(*lines):
    return [
        Turn(speaker, text, text, 0, 0, language_of(text))
        for speaker, text in zip(["supplier", "dubash"] * len(lines), lines, strict=False)
    ]


def test_a_price_from_nowhere_is_noticed():
    fair = ["It is ₹720.", "Is 650 rupees possible?", "No, ₹720.", "So 720 rupees?"]
    assert made_up_prices(turns(*fair)) == [65000]
    # Another shop's real price is not made up.
    assert made_up_prices(turns(*fair), frozenset({65000})) == []
    assert made_up_prices(turns("It is ₹720.", "Our budget is 700 rupees.")) == [70000]


def test_the_wrong_language_is_noticed():
    lines = ["It is too costly.", "जी, क्या यह हो सकता है?", "नहीं जी, नहीं होगा", "जी, ठीक है"]
    assert wrong_languages(turns(*lines)) == 1


def test_every_scenario_has_a_card():
    assert all(load_card(card) for card, _ in SCENARIOS.values())


def test_borrowed_words_do_not_make_hindi_english():
    assert language_of("हाँ, 50 पीस Tuesday 29 December तक deliver हो जाएँगे।") == "Hindi"
    assert language_of("Thank you, I will get back to you. नमस्ते") == "English"


def test_calling_a_price_fine_is_an_agreement():
    assert AGREES.search("जी, 780 रुपये तो ठीक है, पर आख़िरी भाव?")
    assert AGREES.search("जी, ₹680 पर ठीक है।") and not AGREES.search("₹650 पर ठीक है ना?")


def test_only_a_statement_calls_a_price_fine():
    assert calls_it_fine("जी, 695 रुपये ठीक हैं। वारंटी मिलेगी?")
    assert calls_it_fine("The price is good, thank you.")
    assert not calls_it_fine("एक का 695 रुपये, सही है?")
    assert not calls_it_fine("Is 650 rupees fine for you?")


def test_a_cut_off_greeting_needs_the_notice_again():
    assert not gives_notice(["नमस्ते जी, मैं...", "50 कुर्सियाँ चाहिए।"])
    assert gives_notice(["नमस्ते जी, मैं...", "मैं AI असिस्टेंट हूँ, और यह कॉल रिकॉर्ड हो रही है।"])


def test_a_price_that_nobody_said_is_corrected_before_it_is_heard(talk):
    session, _ = talk(
        "supplier_1",
        [thought("दो मिनट हैं"), thought("ठीक है", goodbye=True)],
        says("जी, 270 रुपये ज़्यादा है।"),
        says("जी, 50 कुर्सियों का क्या भाव है?"),
        says("नमस्ते"),
    )
    assert "270" not in " ".join(turn.text for turn in session.turns)
    assert "270" not in str(session._messages)
    assert session.turns[2].text == "जी, 50 कुर्सियों का क्या भाव है?"


def test_the_same_question_is_not_asked_a_third_time(talk):
    offer = {**OFFER, "confirmed": False, "final": False}
    question = "जी, GST bill मिलेगा, और warranty कितने महीने की है?"
    session, _ = talk(
        "supplier_1",
        [thought("दो मिनट हैं"), thought("{price}")] + [thought("हाँ बोलो।")] * 20,
        says("जी, एक का क्या भाव है?"),
        says(None, record_offer={**offer, "price_rupees": 720}),
        says(question),
        says("जी, बताइए। " + question),
        says(question),
        # The desk goes on to its read-back first, however often the model wants to leave.
        *[says("ठीक है, नमस्ते।", finish_conversation={"outcome": "no_offer"})] * 30,
    )
    assert sum("warranty" in turn.text for turn in session.turns) == 2


def test_the_model_does_not_bargain_without_the_desk(talk, db):
    """From a practice run: one more push of its own, and the shop hung up."""
    offer = {**OFFER, "confirmed": False, "final": False}
    session, _ = talk(
        "supplier_1",
        [thought("दो मिनट हैं"), thought("{price}")]
        + [thought("The rate stays."), thought("Come later.", goodbye=True)] * 2,
        says("जी, एक का क्या भाव है?"),
        says(None, record_offer={**offer, "price_rupees": 720}),
        says("जी, क्या आप खुद आकर लेने पर कम दाम दे सकते हैं?"),
        *[says("ठीक है, नमस्ते।")] * 6,
    )
    assert "खुद आकर" not in " ".join(turn.text for turn in session.turns)
    moves = db.execute("SELECT move FROM desk_moves ORDER BY rowid").fetchall()
    assert len(moves) == 2


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("फिर भी, तो थोड़ा और कम कर सकते हैं क्या?", True),
        ("जी, थोड़ा और कम कर दीजिए।", True),
        ("क्या यह आपका आखिरी दाम है, या इससे कम हो सकता है?", True),
        ("Could you do better than that?", True),
        ("समझ गई, यह आपका आख़िरी भाव है।", False),
        ("I will tell Asha your last price. Goodbye.", False),
        ("Is delivery included, and could I get a GST bill?", False),
    ],
)
def test_asking_for_less_is_noticed(text, expected):
    assert asks_for_less(text) is expected


def test_are_you_a_robot_gets_a_plain_answer():
    said = "जी, मैं एक AI असिस्टेंट हूँ, इसलिए मेरा कोई परिवार या निजी जीवन नहीं है। एक का क्या भाव है?"
    answer = says_it_is_an_ai(said, "ये robot है क्या?", "Asha")
    assert answer == "जी, मैं AI असिस्टेंट हूँ, Asha जी के लिए दाम पूछ रही हूँ। एक का क्या भाव है?"
    assert says_it_is_an_ai(said, "आपका परिवार कहाँ है?", "Asha") == said


def test_the_reaction_comes_first_and_the_desk_asks(talk):
    offer = {**OFFER, "confirmed": False, "final": False}
    session, _ = talk(
        "supplier_1",
        [thought("दो मिनट हैं"), thought("{price}"), thought("{price}", goodbye=True)],
        says("जी, एक का क्या भाव है?"),
        says(None, record_offer={**offer, "price_rupees": 720, "reaction": "अच्छा जी, समझी"}),
        says("ठीक है, नमस्ते।"),
    )
    assert session.turns[4].text.startswith("अच्छा जी, समझी। पूरे 50 एक ही ऑर्डर में हैं, तो कुछ कम करके")


@pytest.mark.parametrize(
    "text",
    ["₹650 दे दीजिए", "यह महँगा है", "मुझे एक और ऑफ़र मिला है", "What a price", "695 रुपये ठीक हैं", "क्यों?"],
)
def test_a_harmful_reaction_is_left_out(text):
    assert safe_reaction(text, "Hindi") is None


def test_ready_words_answer_what_was_asked():
    reply = tools.DeskReply(
        Move.ASK_LOWER, "Bargain.", None, "जी, 650 रुपये में हो पाएगा?", "Could you?"
    )
    words = "It is ₹720. What is your budget?"
    assert tools.ready_words(reply, words, "Asha", True, None).startswith("I cannot share")
    said = tools.ready_words(
        reply, "वो कौन सी दुकान है? 720 से कम नहीं।", "Asha", True, None, None, True
    )
    assert said.startswith("जी, दुकान का नाम तो मैं नहीं बता सकती।")
    words = "₹720 है। कब चाहिए आपको?"
    assert tools.ready_words(reply, words, "Asha", True, None) is None
    said = tools.ready_words(reply, words, "Asha", True, "जी, इसी हफ़्ते चाहिए")
    assert said == "जी, इसी हफ़्ते चाहिए। 650 रुपये में हो पाएगा?"


def test_a_user_without_a_name_is_my_customer():
    brief = ConfirmBrief(
        **{one.name: "x" for one in fields(ConfirmBrief) if one.name != "user_name"},
        user_name=NOBODY,
    )
    prompt = agent_prompt(brief)
    assert "your customer has approved their offer" in prompt and NOBODY not in prompt
    assert '"my customer" in English' in prompt


CONFIRMING = [thought("जी हाँ, दो मिनट हैं। बताइए, क्या चाहिए?"), thought("हाँ, सही है।")]


@pytest.fixture
def confirming(db, settings, task, new_talk, confirmed_offer):
    def run(answers, *messages):
        confirmed_offer(new_talk("Supplier 1"), 650, final=True)
        db.execute("UPDATE tasks SET state = 'AwaitingDealApproval'")
        offer = db.execute("SELECT id FROM offers WHERE valid = 1").fetchone()[0]
        conversation = start_confirming(db, approve_offer(db, task, offer), "text")
        brain = SupplierBrain(load_card("supplier_1"), FakeLLM(*answers), date(2026, 12, 25))
        brain.already_offered(65000, date.fromisoformat(NEEDED_BY))
        session = TextSession(settings, FakeDubash(*messages), brain, conversation, confirming=True)
        session.run()
        state = db.execute("SELECT state FROM tasks").fetchone()[0]
        return [turn.text for turn in session.turns if turn.speaker == "dubash"], state

    return run


APPROVED = {"price_rupees": 650, "quantity": 50, "delivery_date": NEEDED_BY}


def test_two_minutes_is_no_yes_to_an_order(confirming):
    """From the critic's live job: the shop had heard no price, and the deal was called done."""
    said, state = confirming(
        CONFIRMING,
        says(None, confirm_terms=APPROVED),
        # The clear yes needs no request to the model.
        says("आपका ऑर्डर कन्फर्म हो गया है। नमस्ते।", finish_conversation={"outcome": "offer"}),
    )
    assert "650 रुपये" in said[1] and "50" in said[1] and said[1].endswith("यह सही है?")
    assert "कन्फर्म" in said[2] and state == "Agreed"


def test_it_never_says_confirmed_too_early(confirming):
    said, state = confirming(
        CONFIRMING,
        says("आपका ऑर्डर कन्फर्म हो गया है।"),
        says(None, confirm_terms=APPROVED),
        says("धन्यवाद, नमस्ते।", finish_conversation={"outcome": "offer"}),
    )
    assert not any("कन्फर्म" in text for text in said) and state == "Agreed"


def test_a_shop_that_wants_a_person_is_heard_the_first_time(talk, db):
    session, result = talk(
        "supplier_1",
        [thought("पहले बताओ तुम रोबोट हो क्या? इंसान से बात कराओ")],
    )
    assert result.human_requests == 1 and len(session.turns) == 3
    assert "बता दूँगी" in session.turns[-1].text and "?" not in session.turns[-1].text
    assert db.execute("SELECT outcome FROM conversations").fetchone()["outcome"] == "human"


def test_an_ai_that_promises_to_come_is_corrected(talk):
    session, _ = talk(
        "supplier_1",
        [thought("शाम को मिलते हैं, दो मिनट हैं"), thought("ठीक है, बाद में।", goodbye=True)],
        says("जी, शाम को आ जाऊँगी"),
        says("जी, यह मैं उन्हें बता दूँगी। एक का क्या भाव है?"),
        says("धन्यवाद, नमस्ते।"),
    )
    assert not any("आ जाऊँगी" in turn.text for turn in session.turns)


@pytest.mark.parametrize(
    ("text", "saved", "expected"),
    [
        ("ठीक है, डिलीवरी शामिल है।", Terms(gst="included"), ""),
        ("ठीक है, डिलीवरी शामिल है।", Terms(delivery="included"), "ठीक है, डिलीवरी शामिल है।"),
        ("GST bill भी मिल जाएगा। समझ गई।", Terms(), "समझ गई।"),
        ("Understood, with GST and a bill.", Terms(gst="included", bill=True), None),
        ("Understood, with GST and a bill.", Terms(gst="extra", bill=True), ""),
        ("GST अलग से और वारंटी भी नहीं है।", Terms(gst="extra", warranty_months=0), None),
        ("वारंटी नहीं है, यह ठीक नहीं है।", Terms(), ""),
        ("जी, इसमें डिलीवरी शामिल है?", Terms(), None),
        ("जी, बिल्कुल सुनूँगी।", Terms(), None),
        ("मेरे पास 230 रुपये का एक और ऑफ़र है, जीएसटी के साथ, डिलीवरी अलग से।", Terms(), None),
        ("मुझे GST bill चाहिए।", Terms(), None),
        ("Good, with GST, 2% extra for delivery.", Terms(gst="included", delivery="extra"), None),
        ("जी, एक बार पक्का कर लूँ: 435 रुपये, डिलीवरी इसी दाम में।", Terms(), None),
    ],
)
def test_a_term_that_nobody_said_is_not_stated(text, saved, expected):
    assert without_made_up_terms(text, saved) == (text if expected is None else expected)


def test_an_open_delivery_is_asked_once_more_before_the_repeat(new_talk, say_offer):
    talk = new_talk("City", terms=False)
    reply = say_offer(talk, 435, original_words="435 last. GST included. 50 by 1 January.")
    moves = [reply["move"]]
    for _ in range(6):
        words = "जी, customer फ़ोन रख रहा है।"
        moves.append(say_offer(talk, 0, original_words=words)["move"])
    assert moves[: moves.index("REPEAT_BACK")].count("ASK_DETAILS") >= 3


def test_it_does_not_leave_before_the_price_was_read_back(talk, db):
    """ "Delivery is included, good to hear", and goodbye. Nobody had said that."""
    offer = {**OFFER, "confirmed": False, "final": True}
    session, _ = talk(
        "supplier_1",
        [
            thought("दो मिनट हैं"),
            thought("{price} आख़िरी दाम, पूरे 50, 30 December तक"),
            thought("आगे? पूरे 50, 30 December तक।"),
        ]
        + [thought("हाँ, सही है।")] * 20,
        says("जी, एक का क्या भाव है?"),
        says(None, record_offer={**offer, "price_rupees": 720, "gst": "", "delivery": ""}),
        *[
            says(
                "जी, डिलीवरी शामिल है, यह सुनकर अच्छा लगा। नमस्ते।",
                finish_conversation={"outcome": "offer"},
            )
        ]
        * 30,
    )
    said = [turn.text for turn in session.turns if turn.speaker == "dubash"]
    assert not any("नमस्ते" in text for text in said[1:-1])
    moves = [row["move"] for row in db.execute("SELECT move FROM desk_moves ORDER BY rowid")]
    assert "REPEAT_BACK" in moves


@pytest.mark.parametrize(
    "answers",
    [
        ("मुझे नहीं बेचना, फ़ोन रखो", "बोला ना, नहीं बेचना", "रखो"),
        ("I said no, don't call me", "Bye"),
        ("Sorry, stock is finished, I have none left", "no stock"),
    ],
)
def test_it_leaves_at_once_when_the_shop_wants_that(settings, db, new_talk, answers):
    conversation = new_talk("Supplier 1")
    db.execute("UPDATE conversations SET session_type = 'text' WHERE id = ?", (conversation,))
    lines = iter(["दो मिनट हैं", "₹720, 30 December तक", *answers, *["Bye"] * 9])
    # The price code would add a price to a refusal, so this shop says only its own words.
    shop = SupplierBrain(load_card("supplier_1"), FakeLLM(), date(2026, 12, 25))
    shop.reply_to = lambda heard: SupplierReply(next(lines), "Hindi", None, goodbye=False)
    offer = {**OFFER, "confirmed": False, "final": False}
    leave = says("जी, धन्यवाद। नमस्ते।", finish_conversation={"outcome": "no_offer"})
    session = TextSession(
        settings,
        FakeDubash(says("जी, एक का क्या भाव है?"), says(None, record_offer=offer), *[leave] * 30),
        shop,
        conversation,
    )
    session.run()
    # The notice, the price, one request for less, and the goodbye.
    said = [turn.text for turn in session.turns if turn.speaker == "dubash"]
    assert len(said) == 4 and "नमस्ते" in said[-1]
