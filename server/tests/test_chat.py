"""An ordinary conversation with Dubash, and what it keeps about a person."""

# ruff: noqa: F811 (`web` and `dubash` are fixtures)

import json
import threading
from datetime import date
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from test_assistant import TODAY, WHOLE, dubash, wait  # noqa: F401
from test_tasks import web  # noqa: F401

from dubash.assistant import Assistant
from dubash.chat import NotUnderstood, schema_for, talk
from dubash.languages import LANGUAGES
from dubash.suppliers.cards import market_of
from dubash.translate import as_a_woman

JOB = {
    "kind": "job",
    "again": None,
    "decision": "none",
    "goodbye": False,
    "name": None,
    "place": None,
    "remember": [],
    "language": "English",
    "reply": "All right.",
}
CHAT = {**JOB, "kind": "talk"}


@pytest.fixture
def chatty(dubash, web):
    """`replies` holds what the model makes of each sentence. After that, everything is a job."""
    dubash.replies, dubash.prompts = [], []
    usual = web.llm.answer

    def answer(messages, **options):
        if not messages[0]["content"].startswith("You are Dubash, a personal"):
            return usual(messages, **options)
        dubash.prompts.append(messages)
        return json.dumps(dubash.replies.pop(0) if dubash.replies else JOB)

    web.llm.answer = answer
    return dubash


def test_a_general_question_gets_an_answer_and_starts_nothing(chatty, db):
    chatty.replies = [{**CHAT, "reply": "I can also compare repair quotes for you."}]
    chatty.hear("What else can you do?")
    assert chatty.line.text == "I can also compare repair quotes for you."
    assert chatty.state == "idle" and chatty.line.listen and not chatty.read
    assert db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 0


def test_the_model_reads_the_earlier_lines(chatty):
    chatty.replies = [{**CHAT, "reply": "Hello Ravi!"}, {**CHAT, "goodbye": True, "reply": "Bye!"}]
    chatty.hear("Hi, I am Ravi")
    chatty.hear("bye")
    lines = [line["content"] for line in chatty.prompts[1][1:]]
    assert lines == ["Hi, I am Ravi", "Hello Ravi!", "bye"]
    assert not chatty.line.listen


def test_a_question_in_the_middle_does_not_lose_the_job(chatty, web):
    chatty.plans = [{**WHOLE, "max_price_rupees": None}, WHOLE]
    chatty.replies = [JOB, {**CHAT, "reply": "Yes, I am an AI. And your highest price?"}, JOB]
    chatty.hear("50 chairs in Jaipur")
    assert chatty.state == "asking"
    chatty.hear("Are you a robot?")
    assert chatty.state == "asking" and "an AI" in chatty.line.text
    chatty.hear("700")
    assert chatty.state == "working" and "50 chairs in Jaipur" in chatty.read[-1]
    wait(chatty, web)


def test_only_code_takes_a_yes(chatty, web, db):
    chatty.hear("chairs")
    wait(chatty, web)
    chatty.replies = [{**CHAT, "reply": "It is from an AI supplier, Sharma Store."}]
    chatty.hear("Who is it from?")
    assert chatty.state == "deciding" and "Sharma Store" in chatty.line.text
    # The model is told what is on the table.
    assert "₹680" in chatty.prompts[-1][0]["content"]
    assert db.execute("SELECT COUNT(*) FROM approvals").fetchone()[0] == 0
    chatty.replies = [{**CHAT, "decision": "no"}]
    chatty.hear("No thank you, I think I will leave it")
    assert chatty.state == "idle" and "Nothing was ordered" in chatty.line.text


def test_other_terms_ask_everybody_again(chatty, web, db):
    chatty.hear("chairs, 700 at most")
    wait(chatty, web)
    first = chatty.task
    chatty.plans = [{**WHOLE, "max_price_rupees": 690}]
    chatty.replies = [{**JOB, "kind": "details", "decision": "no"}]
    chatty.hear("No, I can pay only 690 for one")
    assert chatty.state == "working" and chatty.task != first
    assert "chairs, 700 at most" in chatty.read[-1] and "only 690" in chatty.read[-1]
    assert "at most ₹690. I am asking the suppliers again" in chatty.line.text
    old = db.execute("SELECT state FROM tasks WHERE id = ?", (first,)).fetchone()[0]
    assert old == "Cancelled"
    wait(chatty, web)


def test_a_job_restarts_only_if_something_changed(chatty, web, monkeypatch):
    # The suppliers must still be talking while the user says all this.
    chat, go_on = web.llm.chat, threading.Event()
    monkeypatch.setattr(web.llm, "chat", lambda *a, **o: go_on.wait(10) and chat(*a, **o))
    chatty.hear("chairs, 700 at most")
    first = chatty.task
    chatty.replies = [{**JOB, "kind": "details", "reply": "Yes, that is fair."}]
    chatty.hear("That sounds fair")
    assert chatty.task == first and chatty.line.text == "Yes, that is fair."
    chatty.plans = [{**WHOLE, "item": "a table"}]
    chatty.hear("I also need a table")
    assert chatty.task == first and "one job at a time" in chatty.line.text
    chatty.hear("Yes, go ahead")
    assert chatty.task == first and "one job" not in chatty.line.text
    chatty.plans = [{**WHOLE, "quantity": 20}]
    chatty.hear("Make it 20")
    assert chatty.task != first and "20 plastic chairs" in chatty.line.text
    go_on.set()
    wait(chatty, web)


def test_a_new_request_after_a_failed_one_starts_clean(chatty, web):
    """From a live try: chairs asked for after a phone were mixed with the phone."""
    web.llm.price = 720
    chatty.plans = [{**WHOLE, "item": "iPhone"}]
    chatty.hear("an iPhone, 700")
    wait(chatty, web)
    assert chatty.state == "asking" and "No offer" in chatty.line.text
    asked = chatty.task
    chatty.replies = [{**JOB, "kind": "job"}]
    chatty.hear("Yes, go ahead")
    assert chatty.task == asked and "The lowest price was ₹720" in chatty.line.text
    chatty.plans = [WHOLE]
    chatty.hear("Then I need 50 chairs, 700")
    assert chatty.task != asked and "iPhone" not in "".join(chatty._said)
    wait(chatty, web)


def test_a_new_request_leaves_the_offer(chatty, web):
    chatty.hear("chairs")
    wait(chatty, web)
    chatty.plans = [{**WHOLE, "job": "repair", "item": "the repair of a tap"}]
    chatty.hear("My tap is leaking, get it repaired")
    assert chatty.state == "working" and chatty._said[0].startswith("User: My tap")
    assert chatty.memory()["jobs"][-1]["ended"] == "they said no to the offer"
    wait(chatty, web)


def test_the_same_question_is_not_asked_twice(chatty):
    chatty.plans = [{**WHOLE, "max_price_rupees": None}]
    chatty.replies = [JOB, {**JOB, "kind": "details", "reply": "They are AIs. Your limit?"}]
    chatty.hear("50 chairs in Jaipur")
    chatty.hear("Are these shops real")
    assert chatty.line.text == "They are AIs. Your limit?" and chatty.state == "asking"


def test_the_whole_conversation_can_be_shown(chatty, web):
    chatty.hear("chairs")
    task = chatty.task
    wait(chatty, web)
    asked, started, result = chatty.as_json()["chat"]
    assert (asked["who"], asked["text"], asked["language"]) == ("you", "chairs", "en-IN")
    assert started["who"] == "dubash" and started["task"] == task and started["offer"] is None
    assert result["offer"]["price_paise"] == 68000 and result["offer"]["total_paise"] == 3400000
    assert result["offer"]["all_in_total_paise"] >= 3400000
    chatty.start_over()
    now = chatty.as_json()
    assert (now["state"], now["chat"], now["task"], now["say"]["text"]) == ("idle", [], None, "")
    assert now["memory"]["language"] == "English"


def test_an_earlier_job_can_be_done_again(chatty, web):
    chatty.hear("chairs")
    wait(chatty, web)
    chatty.hear("yes")
    web.manager.wait(chatty.task)
    chatty.look()
    kept = chatty.memory()["jobs"]
    assert len(kept) == 1 and kept[0]["best"] == "680" and kept[0]["limit"] == "700"
    chatty.replies = [{**JOB, "again": 1}]
    chatty.hear("Do the chairs one more time")
    assert "earlier job: 50 x plastic chairs, in Jaipur, at most 700 rupees" in chatty.read[-1]
    assert chatty.state == "working" and "same as last time: 50 plastic chairs" in chatty.line.text
    assert "Earlier job 1: 50 x plastic chairs" in chatty.prompts[-1][0]["content"]
    wait(chatty, web)


def test_preferences_are_kept_but_nothing_private(chatty):
    likes = ["Prefers steel", "Card pin is 1234", "Phone 9829012345", "Prefers steel"]
    chatty.replies = [{**CHAT, "remember": likes, "place": "Pune", "name": "Ravi"}]
    chatty.hear("I prefer steel")
    assert chatty.memory()["likes"][0] == "Prefers steel" and len(chatty.memory()["likes"]) <= 2
    assert not any("1234" in like or "98290" in like for like in chatty.memory()["likes"])
    assert chatty.about() == {"name": "Ravi", "place": "Pune", "language": "English"}
    chatty.forget()
    assert not any(chatty.memory().values())


def test_a_browser_brings_its_memory_back_only_into_an_empty_one(web):
    kept = {"name": "Sana", "place": "", "language": "Hindi", "likes": ["Runs a tea shop"]}
    job = {"item": "cups", "quantity": 20, "job": "buy", "limit": "30"}
    now = web.post("/api/assistant/memory", json={**kept, "jobs": [job]}).json()
    assert now["memory"]["likes"] == ["Runs a tea shop"] and now["about"]["name"] == "Sana"
    now = web.post("/api/assistant/memory", json={"name": "Other"}).json()
    assert now["about"]["name"] == "Sana"
    assert web.delete("/api/assistant/memory").json()["memory"] == {"likes": [], "jobs": []}


class Model:
    def __init__(self, *replies):
        self.replies = list(replies)

    def answer(self, messages, **options):
        return json.dumps({**CHAT, **self.replies.pop(0)})


def say(model, words="Hello", **more):
    more = {"language": "English", "now": "No job.", "memory": "Nothing.", **more}
    return talk(model, words, [], today=date(2026, 12, 28), **more).reply


@pytest.mark.parametrize(
    "untrue", ["Chairs cost ₹450 there.", "I have ordered it.", "आपका ऑर्डर हो गया है।"]
)
def test_an_invented_price_or_deal_is_never_said(untrue):
    assert say(Model({"reply": untrue}, {"reply": "I can ask."})) == "I can ask."
    with pytest.raises(NotUnderstood):
        say(Model({"reply": untrue}, {"reply": untrue}))


def test_known_amounts_may_be_said():
    assert say(Model({"reply": "It was ₹640."}), memory="best offer 640 rupees") == "It was ₹640."


def test_hindi_fits_the_voice():
    assert as_a_woman("मैं यह करूँगा। जी, समझता हूँ।", "Hindi") == "मैं यह करूँगी। जी, समझती हूँ।"
    assert as_a_woman("मैं पक्का नहीं कर सकता।", "Hindi") == "मैं पक्का नहीं कर सकती।"
    assert as_a_woman("यह हो सकता है।", "Hindi") == "यह हो सकता है।"


def test_every_language_can_be_spoken():
    assert all(LANGUAGES[name].voice for name in LANGUAGES)


def test_prices_differ_from_day_to_day_but_not_within_one():
    markets = {market_of("chairs", date(2026, 12, day)) for day in range(1, 21)}
    assert len(markets) == 20 and all(0.94 <= one <= 1.06 for one in markets)
    assert market_of("Chairs", date(2026, 12, 1)) == market_of("chairs", date(2026, 12, 1))


def test_a_short_answer_in_another_script_changes_the_language(chatty, web):
    chatty.hear("chairs")
    wait(chatty, web)
    chatty.hear("नहीं")
    assert chatty.line.language == "Hindi" and "कुछ भी ऑर्डर नहीं" in chatty.line.text


def test_the_language_follows_the_latest_sentence(chatty):
    chatty.replies = [{**CHAT, "language": "Hindi", "reply": "नमस्ते जी।"}, CHAT, CHAT]
    chatty.hear("नमस्ते, आप कौन हैं?")
    chatty.hear("OK")
    assert "so reply in Hindi" in chatty.prompts[-1][0]["content"]
    chatty.hear("Are those real shops?")
    assert "so reply in English" in chatty.prompts[-1][0]["content"]


def test_a_restart_does_not_lose_the_job_in_silence(chatty, web):
    chatty.hear("50 chairs in Jaipur, 700")
    before = chatty.as_json()
    wait(chatty, web)
    lines = [
        {"who": one["who"], "text": one["text"], "language": "English"} for one in chatty._chat
    ]
    new = Assistant(web.manager, chatty.database, web.llm, search=object())
    assert new.as_json()["born"] != before["born"]
    new.pick_up(lines[:2], before["request"], True)
    assert "50 chairs in Jaipur, 700" in new.line.text and new.state == "idle"
    assert new.as_json()["request"] == ["User: 50 chairs in Jaipur, 700"]
    new.hear("Yes")
    assert new.state == "working" and new.as_json()["chat"][0]["text"] == lines[0]["text"]
    wait(new, web)


def test_an_open_question_survives_a_restart(chatty, web):
    chatty.plans = [{**WHOLE, "max_price_rupees": None}, WHOLE]
    chatty.hear("50 chairs")
    request = chatty.as_json()["request"]
    new = Assistant(web.manager, chatty.database, web.llm, search=object())
    new.pick_up([], request, False)
    new.hear("700 at most")
    assert new.state == "working" and "50 chairs" in chatty.read[-1]
    wait(new, web)


def test_a_refused_change_keeps_the_job(chatty, web):
    chatty.hear("chairs, 700 at most")
    first = chatty.task

    def full(what):
        if what == "talk":
            raise HTTPException(429, "Come back tomorrow.")

    chatty.count = full
    chatty.plans = [{**WHOLE, "quantity": 20}]
    chatty.hear("Make it 20")
    assert chatty.task == first and chatty.line.text == "Come back tomorrow."
    wait(chatty, web)


def test_the_reply_follows_the_language_of_the_last_words():
    said = [{**CHAT, "reply": "जी, ये AI सप्लायर हैं, असली दुकानें नहीं।"}, {**CHAT, "reply": "AI shops."}]

    class LLM:
        def answer(self, messages, **options):
            return json.dumps(said.pop(0))

    facts = {"today": TODAY, "now": "", "memory": "", "language": "English"}
    assert talk(LLM(), "are they real shops?", [], **facts).reply == "AI shops."
    said[:] = [{**CHAT, "language": "Hindi", "reply": "जी, अब हिंदी में बात करते हैं।"}]
    assert talk(LLM(), "speak Hindi please", [], **facts).language == "Hindi"


BENGALI_PROMISE = "আমি City Traders এবং Verma Stores-কে একবার আরও জিজ্ঞেস করছি। একটু দাঁড়ান।"
BENGALI = {**CHAT, "language": "Bengali"}


@pytest.mark.parametrize(
    "words",
    [
        "একটু কম হবে?",
        "દામ થોડા ઓછા થશે?",
        "ಸ್ವಲ್ಪ ಕಡಿಮೆ ಆಗುತ್ತಾ?",
        "കുറച്ചുകൂടി കുറയ്ക്കാമോ?",
        "थोडं कमी होईल का?",
        "ଟିକେ କମ୍ ହେବ କି?",
        "ਥੋੜਾ ਘੱਟ ਹੋ ਸਕਦਾ ਹੈ?",
        "கொஞ்சம் குறைக்க முடியுமா?",
        "కొంచెం తగ్గించగలరా?",
        "ధర కొంచెం తక్కువ చేయండి",
        "விலை ரொம்ப அதிகம்",
        "দাম একটু বেশি",
    ],
)
def test_a_bit_less_starts_calls_in_every_language(chatty, web, words):
    chatty.hear("chairs")
    wait(chatty, web)
    asked = len(chatty.prompts)
    chatty.hear(words)
    assert chatty.state == "working" and chatty._wished and len(chatty.prompts) == asked
    wait(chatty, web)


def test_the_model_can_tell_that_they_want_less(chatty, web):
    chatty.hear("chairs")
    wait(chatty, web)
    chatty.replies = [{**BENGALI, "less": True, "reply": BENGALI_PROMISE, "english": "Asking."}]
    chatty.hear("আর একটু দেখুন না দামটা")
    assert chatty.state == "working" and chatty._wished
    wait(chatty, web)


@pytest.mark.parametrize("kind", ["talk", "details"])
def test_no_language_hides_a_promise_without_calls(chatty, web, kind):
    chatty.hear("chairs")
    wait(chatty, web)
    promise = {
        **BENGALI,
        "kind": kind,
        "reply": BENGALI_PROMISE,
        "english": "I am asking City Traders and Verma Stores once more. Please wait a little.",
    }
    chatty.replies = [promise, promise]
    chatty.hear("ওদের সঙ্গে কথা বলুন")
    assert chatty.state == "deciding" and BENGALI_PROMISE not in chatty.line.text


@pytest.mark.parametrize("language", list(LANGUAGES))
def test_the_checks_get_words_that_they_can_read(language):
    fields = schema_for(language)["json_schema"]["schema"]
    assert ("english" in fields["required"]) is (language not in ("Hindi", "English"))
    assert list(fields["properties"]) == fields["required"]


def test_a_whole_new_request_is_not_the_same_as_last_time(chatty, web):
    earlier = {
        "item": "plastic chairs",
        "quantity": 40,
        "job": "buy",
        "limit": "650",
        "best": "325",
        "supplier": "City Traders",
        "place": "",
        "day": "2026-12-27",
        "ended": "agreed",
    }
    chatty.restore([], [earlier])
    chatty.remember(language="Bengali")
    chatty.replies = [{**JOB, "language": "Bengali", "again": 1}]
    chatty.hear("কলকাতায় ৩০টা স্টিলের বোতল চাই, একটার দাম সর্বোচ্চ ৩০০ টাকা, ২ জানুয়ারির মধ্যে")
    assert chatty.state == "working" and not chatty._again
    wait(chatty, web)


@pytest.mark.parametrize(
    "words",
    [
        "આ જ કેમ?",
        "এটাই কেন?",
        "ಇದೇ ಯಾಕೆ?",
        "ഇത് എന്തുകൊണ്ട്?",
        "हाच का?",
        "ଏହି ଦୋକାନ କାହିଁକି?",
        "ਇਹੀ ਕਿਉਂ?",
        "ஏன் இந்த கடை?",
        "ఇదే ఎందుకు?",
        "সবচেয়ে সস্তা কোনটা?",
        "સૌથી સસ્તું કયું?",
    ],
)
def test_why_this_one_calls_nobody_in_any_language(chatty, web, words):
    chatty.hear("chairs")
    wait(chatty, web)
    asked = len(chatty.prompts)
    chatty.hear(words)
    assert chatty.state == "deciding" and len(chatty.prompts) == asked
    assert "Sharma Store" in chatty.line.text


def test_a_why_is_no_wish_even_if_the_model_says_so(chatty, web):
    chatty.hear("chairs")
    wait(chatty, web)
    chatty.replies = [{**BENGALI, "less": True, "reply": "City Traders.", "english": "City."}]
    chatty.hear("সিটি কেন")
    assert chatty.state == "deciding"


def test_what_the_second_calls_brought_is_told_in_every_language(chatty, web, db):
    def from_english(text, language, names=()):
        return f"{language}: {text}"

    chatty.translator = web.manager._translator = SimpleNamespace(from_english=from_english)
    chatty.hear("કુરસીઓ જોઈએ")
    wait(chatty, web)
    assert chatty.line.text.startswith("Gujarati: I spoke to four AI suppliers. Gujarati:")
    chatty.hear("થોડું ઓછું થશે?")
    wait(chatty, web)
    assert chatty.line.text.startswith("Gujarati: I asked ")


def test_a_shop_that_was_not_reached_again_is_named(chatty, web, db):
    chatty.hear("chairs")
    wait(chatty, web)
    chatty.hear("a bit less please")
    names = chatty._wished[2]
    web.manager.wait(chatty.task)
    db.execute("UPDATE conversations SET outcome = 'busy' WHERE improves_offer IS NOT NULL")
    db.commit()
    assert "got no answer" in chatty._after_wish(chatty._offer)["English"]
    assert len(names) == 2
