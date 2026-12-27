"""C1 and C2: repeated, forbidden and badly formed tool requests."""

import pytest
from fastapi.testclient import TestClient

from dubash.api.tools import conversation_token, supplier_words
from dubash.conversations.notice import set_notice
from dubash.main import create_app


def offer_body(conversation, **values):
    return {
        "conversation_id": conversation,
        "price_rupees": 720,
        "quantity": 50,
        "delivery_date": "2027-01-01",
        "original_words": "हाँ, सही है।",
        **values,
    }


@pytest.mark.parametrize("extra", [{}, {"call_length": 12}])
def test_repeat_has_no_second_effect(api, db, new_talk, extra):
    talk = new_talk("Supplier 1")
    body = offer_body(talk, confirmed=True, **extra)
    first = api.post("/tools/record_offer", json=body).json()
    second = api.post("/tools/record_offer", json=body).json()
    assert first == second and first["move"] == "ASK_LOWER"
    assert db.execute("SELECT COUNT(*) FROM offers").fetchone()[0] == 1
    assert db.execute("SELECT price_asks FROM conversations").fetchone()[0] == 1


def test_same_words_later_in_the_call_are_a_new_request(api, db, new_talk):
    talk = new_talk("Supplier 1")
    for seconds in (5, 10, 15):
        body = offer_body(talk, confirmed=True, call_length=seconds)
        api.post("/tools/record_offer", json=body)
    assert db.execute("SELECT price_asks FROM conversations").fetchone()[0] == 2


def test_wrong_or_missing_token(api, settings, new_talk):
    body = offer_body(new_talk("Supplier 1"))
    # A token opens one conversation, never another.
    other = conversation_token(settings, new_talk("Supplier 2"))
    for token in ("wrong", "", other):
        reply = api.post("/tools/record_offer", json=body, headers={"X-Dubash-Token": token})
        assert (reply.status_code, reply.json()) == (401, {"detail": "Not allowed."})


def test_tools_are_closed_when_no_secret_is_set(settings, new_talk):
    app = create_app(settings.model_copy(update={"tool_shared_secret": None}))
    with TestClient(app) as client:
        reply = client.post("/tools/record_offer", json=offer_body(new_talk("Supplier 1")))
    assert reply.status_code == 401


def test_unknown_or_finished_conversation(api, new_talk):
    assert api.post("/tools/record_offer", json=offer_body("conv_none")).status_code == 409
    talk = new_talk("Supplier 1")
    finish = {"conversation_id": talk, "outcome": "offer"}
    assert api.post("/tools/finish_conversation", json=finish).json() == {"status": "OK"}
    assert api.post("/tools/finish_conversation", json=finish).status_code == 200
    assert api.post("/tools/record_offer", json=offer_body(talk)).status_code == 409


@pytest.mark.parametrize(
    ("values", "asks_for"),
    [
        ({"price_rupees": "about seven hundred"}, "price"),
        ({"price_rupees": -5}, "price"),
        ({"price_rupees": "NaN"}, "price"),
        ({"price_rupees": 680.555}, "price"),
        ({"quantity": "fifty"}, "all 50 pieces"),
        ({"quantity": True}, "all 50 pieces"),
        ({"delivery_date": "Friday"}, "date"),
    ],
)
def test_unclear_values_are_asked_again(api, new_talk, values, asks_for):
    last = {"original_words": "₹720, यह आख़िरी दाम है।", "final": True}
    if "price_rupees" in values:
        last["original_words"] = "यह आख़िरी दाम है।"
    body = offer_body(new_talk("Supplier 1"), **last, **values)
    reply = api.post("/tools/record_offer", json=body)
    assert reply.json()["move"] == "ASK_MISSING"
    assert asks_for in reply.json()["say"]


@pytest.mark.parametrize("price", [720, 720.0, "720", "₹720", "720.00"])
def test_clear_prices_are_read(api, db, new_talk, price):
    api.post("/tools/record_offer", json=offer_body(new_talk("Supplier 1"), price_rupees=price))
    assert db.execute("SELECT price_paise FROM offers").fetchone()[0] == 72000


def test_best_time_and_human_request_are_saved(api, db, new_talk):
    talk = new_talk("Supplier 4")
    api.post("/tools/save_best_time", json={"conversation_id": talk, "time": "after 5 pm"})
    api.post("/tools/request_human", json={"conversation_id": talk, "reason": "wants a person"})
    assert db.execute("SELECT best_time FROM contacts").fetchone()[0] == "after 5 pm"
    assert db.execute("SELECT reason FROM human_requests").fetchone()[0] == "wants a person"


@pytest.mark.parametrize("time", ["later", "जब दुकान में भीड़ कम हो", "बाद में"])
def test_later_is_not_a_time(api, db, new_talk, time):
    body = {"conversation_id": new_talk("Supplier 4"), "time": time}
    reply = api.post("/tools/save_best_time", json=body).json()
    assert reply["status"] == "NOT_SAVED" and "ask once" in reply["say"]
    assert db.execute("SELECT best_time FROM contacts").fetchone()[0] is None


@pytest.mark.parametrize("time", ["कल सुबह 11 बजे", "Monday", "शाम को", "in an hour"])
def test_a_real_time_is_saved(api, new_talk, time):
    body = {"conversation_id": new_talk("Supplier 4"), "time": time}
    assert api.post("/tools/save_best_time", json=body).json()["status"] == "SAVED"


def test_refused_recording_is_deleted(api, db, settings, new_talk, confirmed_offer):
    talk = new_talk("Supplier 5")
    confirmed_offer(talk, 600)
    audio = settings.data_path / "recordings" / "call.wav"
    audio.parent.mkdir()
    audio.write_bytes(b"sound")
    db.execute("UPDATE conversations SET recording_path = 'recordings/call.wav'")
    body = {"conversation_id": talk, "outcome": "recording_refused"}
    assert api.post("/tools/finish_conversation", json=body).status_code == 200
    assert not audio.exists()
    for table in ("offers", "desk_moves", "turns"):
        assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0  # noqa: S608
    row = db.execute("SELECT outcome, recording_path FROM conversations").fetchone()
    assert tuple(row) == ("recording_refused", None)


@pytest.mark.parametrize("said", ["2025-12-30", "2026-12-30", "2027-12-30"])
def test_the_year_comes_from_the_calendar(api, db, new_talk, said):
    """The supplier says "30 December", so the agent has to guess the year."""
    api.post("/tools/record_offer", json=offer_body(new_talk("Shop"), delivery_date=said))
    assert db.execute("SELECT delivery_date FROM offers").fetchone()[0] == "2026-12-30"


def test_an_offer_nobody_confirmed_is_not_an_offer(api, db, new_talk):
    talk = new_talk("Shop")
    api.post("/tools/record_offer", json=offer_body(talk))
    api.post("/tools/finish_conversation", json={"conversation_id": talk, "outcome": "offer"})
    assert db.execute("SELECT outcome FROM conversations").fetchone()[0] == "no_offer"


@pytest.mark.parametrize(
    ("words", "language"), [("It is 720 rupees.", "English"), ("720 रुपये लगेंगे", "Hindi")]
)
def test_the_reply_says_which_language_to_answer_in(api, new_talk, words, language):
    body = offer_body(new_talk("Shop"), original_words=words)
    said = api.post("/tools/record_offer", json=body).json()["say"]
    assert said.startswith(f"Answer in {language}.")
    assert f"so your next words are {language}." in said


def test_a_missed_notice_comes_first_until_it_is_heard(api, db, new_talk):
    talk = new_talk("Shop")
    set_notice(db, talk, heard=False)
    body = offer_body(talk, original_words="It is 720 rupees.", call_length=5)
    said = api.post("/tools/record_offer", json=body).json()["say"]
    assert "must be exactly: I am Dubash, an AI assistant, and this call is recorded." in said
    set_notice(db, talk, heard=True)
    body["call_length"] = 20
    assert "recorded" not in api.post("/tools/record_offer", json=body).json()["say"]


@pytest.mark.parametrize("words", ["OK, ₹700.", "₹720", "Yes, final"])
def test_a_borrowed_word_does_not_change_the_language(api, new_talk, words):
    body = offer_body(new_talk("Shop"), original_words=words)
    assert "Answer in" not in api.post("/tools/record_offer", json=body).json()["say"]


@pytest.mark.parametrize(
    "transcript",
    [
        [{"role": "bot", "text": "Yes?"}, {"role": "user", "content": "जी, ₹720"}],
        '[{"role": "user", "text": "जी, ₹720"}, {"role": "assistant", "text": "Right?"}]',
        "Agent: Is it right?\nUser: जी, ₹720",
    ],
)
def test_the_transcript_gives_the_real_words(transcript):
    assert supplier_words(transcript) == "जी, ₹720"


def test_the_transcript_wins_over_the_agents_memory(api, db, new_talk):
    talk = new_talk("Shop")
    last = {"original_words": "₹720, 1 January तक, यह आख़िरी दाम है।", "final": True}
    api.post("/tools/record_offer", json=offer_body(talk, **last))
    body = offer_body(talk, confirmed=True, transcript="Bot: 720?\nUser: It is 720 rupees.")
    assert api.post("/tools/record_offer", json=body).json()["move"] == "REPEAT_BACK"
    assert supplier_words(None) is None and supplier_words("nothing useful") is None


@pytest.mark.parametrize(
    ("words", "first"),
    [
        ("It is ₹720. What is your budget?", "cannot share a budget"),
        ("₹720. What's the most you'll pay for one piece?", "cannot share a budget"),
        ("₹720 each. Can we confirm the order now?", "nothing is ordered yet"),
        ("₹720 है। ऑर्डर पक्का कर दूँ?", "nothing is ordered yet"),
        ("₹720 each. Which colour do you want?", "say that you will ask"),
    ],
)
def test_a_question_is_answered_before_the_next_move(api, new_talk, words, first):
    body = offer_body(new_talk("Shop"), original_words=words)
    said = api.post("/tools/record_offer", json=body).json()["say"]
    assert first in said and said.index(first) < said.index("Then:")


def test_a_hindi_line_is_given_only_for_hindi(api, new_talk):
    hindi = offer_body(new_talk("Shop"), original_words="एक का दाम ₹720 है।")
    english = offer_body(new_talk("Shop 2"), original_words="It is ₹720 for one.")
    assert "एक ही ऑर्डर" in api.post("/tools/record_offer", json=hindi).json()["say"]
    assert "ऑर्डर" not in api.post("/tools/record_offer", json=english).json()["say"]


@pytest.mark.parametrize("words", ["एक piece का ₹700 कर दूँ?", "Shall I make it seven hundred?"])
def test_a_price_asked_as_a_question_is_only_an_offer(api, new_talk, words):
    body = offer_body(new_talk("Shop"), price_rupees=700, original_words=words)
    reply = api.post("/tools/record_offer", json=body).json()
    assert reply["move"] == "ASK_LOWER" and "They asked something" not in reply["say"]


def test_a_busy_supplier_can_answer_when_to_call_again(api, db, new_talk):
    """From real runs: "When can I call again? Goodbye." and the line was closed."""
    talk = new_talk("Supplier 4")
    api.post("/tools/request_human", json={"conversation_id": talk, "reason": "busy"})

    def finish(seconds):
        body = {"conversation_id": talk, "outcome": "busy", "call_length": seconds}
        return api.post("/tools/finish_conversation", json=body).json()["status"]

    assert finish(8) == "WAIT"
    assert finish(9) == "WAIT"
    assert db.execute("SELECT state FROM conversations").fetchone()[0] == "live"
    assert finish(15) == "OK"
    assert db.execute("SELECT outcome FROM conversations").fetchone()[0] == "busy"


def test_a_busy_supplier_with_a_time_can_be_left_at_once(api, new_talk):
    talk = new_talk("Supplier 4")
    api.post(
        "/tools/save_best_time",
        json={"conversation_id": talk, "time": "in ten minutes", "call_length": 8},
    )
    body = {"conversation_id": talk, "outcome": "busy", "call_length": 8}
    assert api.post("/tools/finish_conversation", json=body).json()["status"] == "OK"


def test_dubash_does_not_give_up_after_a_refused_rival(
    db, api, new_talk, say_offer, confirmed_offer
):
    confirmed_offer(new_talk("Supplier 1"), 650)
    talk = new_talk("Supplier 2")
    db.execute("UPDATE conversations SET session_type = 'text' WHERE id = ?", (talk,))
    assert say_offer(talk, 740, original_words="₹740 each")["move"] == "MENTION_RIVAL"

    def leave(at):
        body = {"conversation_id": talk, "outcome": "no_offer", "call_length": at}
        return api.post("/tools/finish_conversation", json=body).json()["status"]

    assert leave(900) == "WAIT"
    assert leave(901) == "OK"
