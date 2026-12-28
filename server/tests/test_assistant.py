"""The app's voice: one request, no steps to approve, and one decision at the end."""

# ruff: noqa: F401, F811 (`web` is a fixture)

import json
import time
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from test_tasks import READ, TODAY, web

from dubash.assistant import Assistant
from dubash.clock import india_today, now, to_text
from dubash.consent import leaves_it, says_yes
from dubash.finder.saved import SavedShops
from dubash.finder.suppliers import Found
from dubash.finder.web import SearchFailed
from dubash.planner.plan import make_plan
from dubash.suppliers.market import estimate
from dubash.weigh import dropped, offers_to_weigh, question_about

WHOLE = {**READ, "place": "Jaipur", "user_language": "English"}


@pytest.fixture
def dubash(web, settings, monkeypatch):
    """Dubash with a scripted model. `plans` holds what it reads from each request."""
    monkeypatch.setattr("dubash.assistant.india_today", lambda: TODAY)
    monkeypatch.setattr("dubash.assistant.find_suppliers", lambda *asked, **more: [])
    one = Assistant(web.manager, settings.database_path, web.llm, search=object())
    one.plans, one.read = [WHOLE], []
    usual = web.llm.answer

    def answer(messages, **options):
        if messages[0]["content"].startswith("Read a request"):
            one.read.append(messages[1]["content"])
            return json.dumps(one.plans.pop(0) if len(one.plans) > 1 else one.plans[0])
        return usual(messages, **options)

    web.llm.answer = answer
    return one


def wait(dubash, web):
    web.manager.wait(dubash.task)
    if dubash._searching:
        dubash._searching.join(5)
    dubash.look()


def test_one_sentence_leads_to_one_question(dubash, web, db):
    dubash.hear("50 plastic chairs in Jaipur within a week, at most 700 rupees each.")
    assert dubash.state == "working" and "on it" in dubash.line.text
    wait(dubash, web)
    assert dubash.state == "deciding" and "₹680" in dubash.line.text
    assert dubash.line.text.startswith("I spoke to four AI suppliers.")
    # Nothing is approved until the user says yes to what was spoken.
    assert db.execute("SELECT COUNT(*) FROM approvals").fetchone()[0] == 0
    offer = dubash._offer
    dubash.hear("Yes, go ahead.")
    web.manager.wait(dubash.task)
    dubash.look()
    assert dubash.state == "done" and "practice with AI suppliers" in dubash.line.text
    assert [row[0] for row in db.execute("SELECT offer_id FROM approvals")] == [offer]


def test_it_asks_once_for_everything_that_is_missing(dubash, web):
    lacking = {**WHOLE, "max_price_rupees": None, "quantity": None, "place": None}
    dubash.plans = [lacking, WHOLE]
    dubash.hear("I need plastic chairs.")
    assert dubash.state == "asking" and dubash.task is None
    for part in ("how many", "the most you will pay", "area and town"):
        assert part in dubash.line.text
    dubash.hear("50, up to 700, in Jaipur")
    assert dubash.state == "working"
    # The model reads the first words too, and what was asked.
    assert "I need plastic chairs." in dubash.read[1] and "50, up to 700" in dubash.read[1]
    wait(dubash, web)


def test_a_missing_day_means_within_a_week(dubash, web, db):
    dubash.plans = [{**WHOLE, "needed_by": None}]
    dubash.hear("chairs")
    wait(dubash, web)
    assert db.execute("SELECT needed_by FROM tasks").fetchone()[0] == "2027-01-01"


@pytest.mark.parametrize(
    "words",
    [
        "No, leave it.",
        "leave it",
        "नहीं, रहने दो",
        "ठीक है, अभी के लिए छोड़ दो",
        "வேண்டாம்",
        "வேண்டாம், விடுங்க",
        "వదిలేయండి",
    ],
)
def test_a_no_orders_nothing(dubash, web, db, words):
    dubash.hear("chairs")
    task = dubash.task
    wait(dubash, web)
    dubash.hear(words)
    # A Hindi no gets a Hindi answer, also after an English request.
    assert dubash.state == "idle"
    assert "Nothing was ordered" in dubash.line.text or "कुछ भी ऑर्डर नहीं" in dubash.line.text
    assert db.execute("SELECT state FROM tasks WHERE id = ?", (task,)).fetchone()[0] == "Cancelled"
    assert db.execute("SELECT COUNT(*) FROM approvals").fetchone()[0] == 0


@pytest.mark.parametrize(
    ("words", "answer"),
    [
        ("Yes.", True),
        ("हाँ, कर दो", True),
        ("Go ahead", True),
        ("ஆம்", True),
        ("হ্যাঁ", True),
        ("ਹਾਂ ਜੀ", True),
        ("અવશ્ય, હા", True),
        ("होय", True),
        ("No", False),
        ("Yes, no wait", False),
        ("Don't do it", False),
        ("మాకు వద్దు", False),
        ("नको", False),
        ("ना", False),
        ("ना।", False),
        ("जी ना, रहने दीजिए", False),
        ("না।", False),
        ("हाँ, कर दो ना", True),
        ("Yes, go ahead", True),
        ("हाँ, आगे बढ़िए", True),
        ("जी हाँ, ठीक है, कर दीजिए।", True),
        ("OK, sounds good. Thank you!", True),
        ("Yes please, that's fine", True),
        ("haan, book kar do", True),
        ("Yes, take it", True),
        ("ok final karo", True),
        ("Yes, thank you", True),
        ("ok, thanks", None),
        ("ठीक है, धन्यवाद", None),
        ("theek hai, kar do", True),
        ("ठीक आहे, करा", True),
        ("ଠିକ୍ ଅଛି", True),
        ("ਠੀਕ ਹੈ ਜੀ", True),
        ("ಸರಿ, ಮಾಡಿ", True),
        ("ശരി, ചെയ്യൂ", True),
        ("சரி, உறுதி செய்யுங்கள்", True),
        ("సరే, కన్ఫర్మ్ చేయండి", True),
        ("হ্যাঁ, নিশ্চিত করুন", True),
        ("ಸರಿ, ಖಚಿತಪಡಿಸಿ", True),
        ("ശരി, ഉറപ്പിക്കൂ", True),
        ("હા, પાક્કું કરો", True),
        ("ਹਾਂ ਜੀ, ਪੱਕਾ ਕਰੋ", True),
        ("ହଁ, ନିଶ୍ଚିତ କରନ୍ତୁ", True),
        ("हो, पक्कं करा", True),
        ("हाँ, कन्फर्म कर दीजिए", True),
        ("உறுதி செய்ய வேண்டாம்", False),
        ("কনফার্ম করবেন না", False),
        ("ಖಚಿತಪಡಿಸಬೇಡಿ", False),
        ("హా, కన్ఫర్మ్ చేయవద్దు", False),
        ("ഉറപ്പിക്കണ്ട", None),
        ("சரி, உறுதி செய்யுங்கள், ஆனால் விலை அதிகம்", None),
        ("হ্যাঁ, নিশ্চিত করুন কিন্তু দাম কমান", None),
        ("હા, પાક્કું કરો પણ મોંઘું છે", None),
        ("हो, पक्कं करा पण किंमत जास्त आहे", None),
        ("leave it", False),
        ("ठीक है, छोड़ दो", False),
        ("பரவாயில்லை", None),
        ("விடுங்க", False),
        ("వదిలేయండి", False),
        ("ছেড়ে দিন", False),
        ("રહેવા દો", False),
        ("ਛੱਡ ਦਿਓ", False),
        ("leave it at the gate", None),
        # A visitor's words. Dubash once confirmed the deal after this.
        ("Ok that is too expensive", None),
        ("ok thats too much", None),
        ("Sure sounds pricey", None),
        ("Okay, what about the delivery", None),
        ("Yes I said 600", None),
        ("Sure, make it 20", None),
        ("OK wait", None),
        ("Yes and also a table", None),
        ("Right", None),
        ("Thanks", None),
        ("good", None),
        ("ठीक है, बहुत महंगा है", None),
        ("हाँ महंगा है", None),
        ("ठीक है पर दाम ज़्यादा है", None),
        ("हाँ, कल बताती हूँ", None),
        ("theek hai, bahut mehenga hai", None),
        ("ঠিক আছে, খুব দামি", None),
        ("હા, બહુ મોંઘું છે", None),
        ("ಸರಿ, ತುಂಬಾ ದುಬಾರಿ", None),
        ("ശരി, വില കൂടുതലാണ്", None),
        ("ठीक आहे, खूप महाग आहे", None),
        ("ଠିକ୍ ଅଛି, ବହୁତ ଦାମୀ", None),
        ("ਠੀਕ ਹੈ, ਬਹੁਤ ਮਹਿੰਗਾ ਹੈ", None),
        ("சரி, விலை அதிகம்", None),
        ("సరే, చాలా ఖరీదు", None),
        ("Yes, but ask for less", None),
        ("OK, let me think", None),
        ("Is that okay?", None),
        ("What about Sharma Store", None),
        ("", None),
    ],
)
def test_only_a_plain_yes_is_a_yes(words, answer):
    assert says_yes(words) is answer


@pytest.mark.parametrize(
    ("words", "over"),
    [
        ("leave it", True),
        ("no, leave it for now please", True),
        ("जी नहीं, अभी रहने दीजिए", True),
        ("nahi yaar, chhodo", True),
        ("no", False),
        ("leave it at the gate", False),
        ("leave it to me to pick the colour", False),
        ("shall I leave it?", False),
        ("cancel the delivery and tell me the price", False),
        ("Leave it. I need two table fans", False),
    ],
)
def test_leaving_a_job(words, over):
    assert leaves_it(words) is over


@pytest.mark.parametrize("words", ["Ok that is too expensive", "ठीक है, बहुत महंगा है"])
def test_a_complaint_confirms_nothing(dubash, web, db, words):
    dubash.hear("chairs")
    wait(dubash, web)
    dubash.hear(words)
    # It is a wish for less, so the best suppliers are asked once more.
    assert dubash.state == "working"
    wait(dubash, web)
    assert dubash.state == "deciding"
    assert db.execute("SELECT COUNT(*) FROM approvals").fetchone()[0] == 0


def test_an_unclear_answer_is_asked_again(dubash, web, db):
    dubash.hear("chairs")
    wait(dubash, web)
    dubash.hear("Hmm, the weather is nice")
    assert dubash.state == "deciding" and "clear yes or no" in dubash.line.text
    assert db.execute("SELECT COUNT(*) FROM approvals").fetchone()[0] == 0


def test_changed_terms_ask_again_with_the_new_price(dubash, web, db):
    web.llm.confirm_price = 690
    dubash.hear("chairs")
    wait(dubash, web)
    first = dubash._offer
    dubash.hear("yes")
    web.manager.wait(dubash.task)
    dubash.look()
    assert dubash.state == "deciding" and "nothing is ordered" in dubash.line.text
    assert dubash._offer != first


def test_a_higher_limit_continues_the_same_request(dubash, web, db):
    web.llm.price = 720
    dubash.plans = [WHOLE, {**WHOLE, "max_price_rupees": 750}]
    dubash.hear("chairs, 700 at most")
    wait(dubash, web)
    assert dubash.state == "asking" and "No offer was within your limit" in dubash.line.text
    dubash.hear("Then up to 750")
    assert dubash.state == "working" and "chairs, 700 at most" in dubash.read[1]
    wait(dubash, web)
    assert dubash.state == "deciding" and "₹720" in dubash.line.text


def plan_call(db, task, minutes):
    contact = db.execute("SELECT contact_id FROM task_contacts").fetchone()[0]
    db.execute(
        "INSERT INTO follow_ups (id, task_id, contact_id, session_type, due_at)"
        " VALUES ('f', ?, ?, 'text', ?)",
        (task, contact, to_text(now() + timedelta(minutes=minutes))),
    )


def test_a_busy_supplier_does_not_hold_back_the_result(dubash, web, db):
    """From a visitor's test: one supplier was busy, and no result ever came."""
    dubash.hear("chairs")
    web.manager.wait(dubash.task)
    plan_call(db, dubash.task, 5)
    wait(dubash, web)
    assert dubash.state == "deciding" and "₹680" in dubash.line.text

    # The call back is made all the same, and its better price is told by itself.
    web.llm.price = 640
    db.execute("UPDATE follow_ups SET due_at = ?", (to_text(now()),))
    web.manager.follow_up()
    wait(dubash, web)
    assert dubash.state == "deciding" and "₹640" in dubash.line.text
    assert dubash.line.text.startswith("I have called back")


def test_a_call_back_after_no_good_offer_is_told_too(dubash, web, db):
    web.llm.price = 720
    dubash.hear("chairs")
    web.manager.wait(dubash.task)
    plan_call(db, dubash.task, 5)
    wait(dubash, web)
    assert dubash.state == "asking" and "No offer was within your limit" in dubash.line.text
    web.llm.price = 640
    db.execute("UPDATE follow_ups SET due_at = ?", (to_text(now()),))
    web.manager.follow_up()
    wait(dubash, web)
    assert dubash.state == "deciding" and "₹640" in dubash.line.text


def test_a_short_wait_is_announced(dubash, web, db):
    dubash.hear("chairs")
    web.manager.wait(dubash.task)
    plan_call(db, dubash.task, 0.5)
    wait(dubash, web)
    assert dubash.state == "working" and "asked me to call again" in dubash.line.text
    number = dubash.line.number
    dubash.look()
    assert dubash.line.number == number
    # Asked about it, Dubash tells what it has.
    dubash.hear("What do you have so far?")
    assert dubash.state == "deciding" and "I spoke to four AI suppliers" in dubash.line.text


def test_stop_stops_everything(dubash, web, db):
    dubash.hear("chairs")
    dubash.hear("रुको, रद्द करो")
    assert dubash.state == "idle" and dubash.task is None
    assert db.execute("SELECT state FROM tasks").fetchone()[0] == "Cancelled"


def test_it_remembers_name_town_and_language(dubash, web, db):
    dubash.hear("My name is Sana. I need 50 chairs in Jaipur, at most 700.")
    wait(dubash, web)
    assert dubash.about() == {"name": "Sana", "place": "Jaipur", "language": "English"}
    assert db.execute("SELECT user_name FROM tasks").fetchone()[0] == "Sana"
    dubash.hear("no")
    dubash.plans = [{**WHOLE, "place": None}]
    dubash.hear("50 more chairs, 700")
    assert dubash.state == "working"
    wait(dubash, web)


def test_real_shops_are_found_meanwhile_and_never_mixed_in(dubash, web, db, monkeypatch):
    shop = Found("Wani", "+919829012345", "Jaipur", None, "https://a.in", "a.in")
    monkeypatch.setattr("dubash.assistant.find_suppliers", lambda *asked, **more: [shop])
    dubash.hear("chairs")
    wait(dubash, web)
    assert db.execute("SELECT name FROM shops").fetchone()[0] == "Wani"
    assert dubash.as_json()["steps"][0] == {"who": "shops", "state": "1", "price_paise": None}
    talked = [row[0] for row in db.execute("SELECT name FROM contacts")]
    assert "Wani" not in talked and "Wani" not in dubash.line.text


def test_the_window_talks_to_it(web):
    sounds = SimpleNamespace(
        listen=lambda *asked: SimpleNamespace(text="hello", language_code="en-IN"),
        speak=lambda text, **how: b"RIFF",
    )
    web.app.state.speech = web.app.state.assistant.speech = sounds
    web.app.state.assistant.llm = SimpleNamespace(
        answer=lambda *asked, **more: json.dumps({**WHOLE, "item": None})
    )
    web.app.state.assistant.manager = web.manager
    heard = web.post(
        "/api/assistant/hear", files={"audio": ("a.webm", b"x")}, data={"seconds": "2"}
    ).json()
    assert heard["heard"] == "hello" and heard["state"] == "asking"
    number = heard["say"]["number"]
    assert web.get(f"/api/assistant/voice/{number}").content == b"RIFF"
    assert web.get(f"/api/assistant/voice/{number - 1}").status_code == 404
    kept = web.post("/api/assistant/about", json={"name": "Sana", "place": "Pune"}).json()
    assert kept["name"] == "Sana" and web.get("/api/assistant").json()["about"] == kept


def test_a_far_too_low_limit_ends_without_an_offer(dubash, web, db):
    """A visitor asked for a new phone at 500 rupees, and practice suppliers once agreed."""
    web.llm.price = 134900
    dubash.plans = [{**WHOLE, "item": "iPhone 17 Pro", "quantity": 1, "max_price_rupees": 500}]
    dubash.hear("iPhone 17 Pro for at most 500")
    wait(dubash, web)
    assert "No offer was within your limit. The lowest price was ₹1,34,900" in dubash.line.text
    assert dubash.state == "asking" and dubash._offer is None
    # What it usually costs is worked out without the limit.
    assert "iPhone 17 Pro" in web.llm.priced and "500" not in web.llm.priced


def test_asking_about_a_term_keeps_the_offer(dubash, web, db):
    """From a live try: "ask them about the warranty again" dropped the offer."""
    dubash.hear("chairs")
    wait(dubash, web)
    task, offer = dubash.task, dubash._offer
    dubash.hear("warranty ke liye unse dobara pucho")
    assert (dubash.state, dubash.task, dubash._offer) == ("deciding", task, offer)
    assert "वारंटी" in dubash.line.text and "₹" not in dubash.line.text
    dubash.hear("ask them about the GST bill")
    assert (dubash.state, dubash.task) == ("deciding", task)
    assert db.execute("SELECT COUNT(*) FROM approvals").fetchone()[0] == 0


def test_a_size_and_a_known_brand_in_the_plan(web):
    llm = SimpleNamespace(
        answer=lambda *a, **k: json.dumps(
            {**WHOLE, "item": "iPhone 16", "brand": "Apple", "item_spoken": "आईफ़ोन"}
        )
    )
    assert make_plan(llm, "iPhone 16", TODAY).needs.brand is None
    llm = SimpleNamespace(
        answer=lambda *a, **k: json.dumps(
            {**WHOLE, "item": "mixer grinder", "quantity": 1, "item_spoken": "मिक्सर ग्राइंडर"}
        )
    )
    assert make_plan(llm, "एक 750 watt मिक्सर ग्राइंडर", TODAY).item_spoken.startswith("750 watt")


WANI = Found("Wani", "+919829012345", "Jaipur", None, "https://a.in", "a.in")


@pytest.fixture
def website(dubash, monkeypatch):
    """Like the public website, where the free search must last for everybody."""
    dubash.search_first, dubash.searches = False, []

    def find(search, llm, item, place, **more):
        dubash.searches.append((item, place))
        if isinstance(dubash.found, Exception):
            raise dubash.found
        return dubash.found

    dubash.found = [WANI]
    monkeypatch.setattr("dubash.finder.saved.india_today", lambda: TODAY)
    monkeypatch.setattr("dubash.assistant.find_suppliers", find)
    return dubash


def test_the_website_searches_only_after_a_yes(website, web, db):
    website.hear("chairs")
    wait(website, web)
    assert website.state == "deciding" and not website.searches
    assert website._steps()[0]["state"] == "later"
    website.hear("Yes, go ahead")
    wait(website, web)
    website.look()
    said = " ".join(line["text"] for line in website._chat)
    assert website.state == "done" and len(website.searches) == 1
    assert "1 real shop" in said and db.execute("SELECT name FROM shops").fetchone()[0] == "Wani"


@pytest.mark.parametrize(
    "words",
    [
        "Now find me real shops for this",
        "show me some real shops near me",
        "Can you find actual suppliers for these chairs?",
        "अब इसके लिए असली दुकानें ढूँढो",
        "asli dukaan dikhao",
    ],
)
def test_asking_for_real_shops_keeps_the_job_and_the_offer(website, web, words):
    website.hear("chairs")
    wait(website, web)
    task, offer = website.task, website._offer
    website.hear(words)
    assert (website.state, website.task, website._offer) == ("deciding", task, offer)
    wait(website, web)
    assert len(website.searches) == 1 and "1" in website.line.text
    website.hear(words)
    assert len(website.searches) == 1  # They are known now.
    website.hear("Yes, go ahead")
    assert website.state == "confirming"


def test_real_shops_for_another_thing_are_another_job(website, web):
    website.hear("chairs")
    wait(website, web)
    website.hear("Find me real shops for cement")
    assert not website.searches


@pytest.mark.parametrize("problem", [SearchFailed("full"), HTTPException(429, "full")])
def test_a_failed_search_never_means_that_there_are_no_shops(website, web, problem):
    website.hear("chairs")
    wait(website, web)
    website.found = problem
    website.hear("Now find me real shops for this")
    wait(website, web)
    assert "is not working right now" in website.line.text and website._shops is None
    assert website._steps()[0]["state"] == "failed"
    assert "Never say that you found none" in website._situation()
    website.found = []
    website.hear("Now find me real shops for this")
    wait(website, web)
    assert "found no real shop" in website.line.text and website._steps()[0]["state"] == "0"


def test_the_town_is_asked_for_when_it_is_missing(website, web):
    website.plans = [{**WHOLE, "place": None}]
    website._asked = 1
    website.hear("50 chairs, at most 700")
    if website.state == "asking":
        website.hear("no idea")
    wait(website, web)
    website.hear("find me real shops")
    assert "Tell me the area" in website.line.text and website.state == "deciding"


def test_saved_shops_need_no_search(website, web, tmp_path):
    saved = SavedShops(tmp_path / "shops.json")
    website.search = SimpleNamespace(saved=saved)
    saved.keep("Plastic  chairs", "Jaipur", False, [WANI])
    assert saved.get("plastic chairs", "jaipur", False) == [WANI]
    assert saved.get("plastic chairs", "Pune", False) is None
    website.hear("chairs")
    wait(website, web)
    assert not website.searches and website._shops == 1
    assert website._found_then[0] == ""


def test_an_earlier_search_is_told_with_its_day(website, web, tmp_path):
    website.search = SimpleNamespace(saved=SavedShops(tmp_path / "shops.json"))
    earlier = TODAY - timedelta(days=1)
    website.search.saved.keep("plastic chairs", "Jaipur", False, [WANI], earlier)
    website.hear("chairs")
    wait(website, web)
    website.hear("find me real shops for this")
    assert f"in a search on {earlier.day} " in website.line.text


@pytest.mark.parametrize(
    ("question", "is_deal"),
    [
        ("Shall I lock in the ₹680 offer from Sharma Store?", True),
        ("Should I finalise it?", True),
        ("Do you want me to place the order?", True),
        ("Shall I lock in the ₹600 offer?", False),
        ("Shall I ask them to confirm the warranty?", False),
        ("Shall I go ahead with Gupta Traders?", False),
        ("Would you like to know more?", False),
    ],
)
def test_a_yes_counts_for_a_question_about_this_offer(dubash, web, question, is_deal):
    dubash.hear("chairs")
    wait(dubash, web)
    dubash._proposal = question
    dubash.hear("Yes, go ahead")
    assert (dubash.state == "confirming") is is_deal
    wait(dubash, web)


def test_a_shop_they_do_not_want_is_really_gone(dubash, web, db):
    dubash.hear("chairs")
    wait(dubash, web)
    first = db.execute(
        "SELECT name FROM contacts JOIN conversations ON contacts.id = contact_id"
        " JOIN offers ON offers.conversation_id = conversations.id WHERE offers.id = ?",
        (dubash._offer,),
    ).fetchone()["name"]
    before = dubash._offer
    dubash.hear(f"I don't want {first}")
    assert f"{first} is out" in dubash.line.text and dubash.state in ("deciding", "asking")
    assert dubash._offer != before
    left = [one["name"] for one in offers_to_weigh(db, dubash.task)[0]]
    assert first not in left
    while dubash.state == "deciding":
        dubash.hear(f"remove {left.pop(0)}")
    assert "Nobody else" in dubash.line.text
    state = db.execute("SELECT state FROM tasks WHERE id = ?", (dubash.task,)).fetchone()[0]
    assert state == "NoGoodOffer"


@pytest.mark.parametrize(
    ("words", "gone"),
    [
        ("I don't want Sharma Store", True),
        ("I don't want to buy from Sharma", True),
        ("no, not Sharma Store", True),
        ("anyone but Sharma Store", True),
        ("can you take Sharma Store off the list?", True),
        ("Sharma Store nahi chahiye", True),
        ("शर्मा स्टोर को हटा दो", True),
        ("शर्मा से नहीं लेना", True),
        ("Sharma Store", False),
        ("why not Sharma Store?", False),
        ("but Sharma Store is cheaper", False),
        ("don't forget Sharma Store", False),
        ("I don't want the Sharma Store warranty", False),
        ("I don't want Sharma Store, I want City Traders", False),
        ("yes, go with Sharma Store", False),
    ],
)
def test_which_words_drop_a_shop(words, gone):
    shops = [{"name": "Sharma Store"}, {"name": "City Traders"}]
    assert (dropped(words, shops) is not None) is gone


def test_the_list_of_offers_is_written_by_code(dubash, web, db):
    dubash.hear("chairs")
    wait(dubash, web)
    offers = offers_to_weigh(db, dubash.task)[0]
    dubash.hear("What are the offers?")
    assert all(f"{one['name']}: ₹" in dubash.line.text for one in offers)
    dubash.hear(f"I don't want {offers[0]['name']}")
    dubash.hear("What are the offers?")
    assert f"{offers[0]['name']} is out, as you wished." in dubash.line.text
    assert f"{offers[0]['name']}: ₹" not in dubash.line.text
    assert "Do not count or list it as an offer" in dubash._situation()


@pytest.mark.parametrize(
    ("words", "kind"),
    [
        ("What are the offers?", "list"),
        ("what offers do we have", "list"),
        ("show me the offers", "list"),
        ("kya kya offer mile", "list"),
        ("क्या-क्या दाम मिले?", "list"),
        ("सारे ऑफ़र बताओ", "list"),
        ("what are the payment terms?", None),
        ("what is the price?", None),
        ("find me offers for 20 chairs", None),
    ],
)
def test_who_asks_for_the_list(words, kind):
    asked = question_about(words, ["Sharma Store", "City Traders"])
    assert (asked and asked.kind) == kind


def test_twenty_pieces_cost_less_than_one_and_more_than_a_hundred():
    def price(count):
        return estimate(None, "buy", "blankets", count, [], TODAY).paise

    assert price(1) > price(20) > price(50) > price(100) == price(500)
