"""The user's side in 11 languages, and reading a bill or a quote."""

import io
import json
from datetime import date
from types import SimpleNamespace

import httpx
import pytest
from pypdf import PdfWriter
from sarvamai import SarvamAI
from test_tasks import CARD, READ, TODAY, start, web  # noqa: F401

from dubash import documents
from dubash.credits import BudgetReached, CreditGuard
from dubash.documents import DocumentProblem, SarvamDocuments
from dubash.language_check import REQUESTS, wrong_in
from dubash.languages import LANGUAGES, language_of_request
from dubash.planner.days import day_named, weekday_named
from dubash.planner.plan import make_plan
from dubash.translate import NumbersChanged, SarvamTranslate, as_a_woman, numbers_in

PHOTO = b"\xff\xd8\xff photo"
BILL = """Gupta Furniture, GSTIN 08ABCDE1234F1Z5, Phone 98290 12345
Plastic chair | 50 | 720.00 | 36,000.00"""


@pytest.fixture
def guard(db, settings) -> CreditGuard:
    return CreditGuard(settings.database_path, settings)


def client_that(handle) -> SarvamAI:
    http = httpx.Client(transport=httpx.MockTransport(handle))
    return SarvamAI(api_subscription_key="fake", httpx_client=http)


@pytest.mark.parametrize(
    ("words", "guess", "language"),
    [
        ("எனக்கு 50 பிளாஸ்டிக் நாற்காலிகள் வேண்டும்", "Hindi", "Tamil"),
        ("నాకు 50 ప్లాస్టిక్ కుర్చీలు కావాలి", "Hindi", "Telugu"),
        ("আমার 50টা প্লাস্টিকের চেয়ার দরকার", "Hindi", "Bengali"),
        ("મારે 50 પ્લાસ્ટિકની ખુરશી જોઈએ", "Hindi", "Gujarati"),
        ("ನನಗೆ 50 ಪ್ಲಾಸ್ಟಿಕ್ ಕುರ್ಚಿಗಳು ಬೇಕು", "Hindi", "Kannada"),
        ("എനിക്ക് 50 പ്ലാസ്റ്റിക് കസേരകൾ വേണം", "Hindi", "Malayalam"),
        ("ମୋର 50ଟି ପ୍ଲାଷ୍ଟିକ ଚେୟାର ଦରକାର", "Hindi", "Odia"),
        ("ਮੈਨੂੰ 50 ਪਲਾਸਟਿਕ ਦੀਆਂ ਕੁਰਸੀਆਂ ਚਾਹੀਦੀਆਂ ਹਨ", "Hindi", "Punjabi"),
        ("मला 50 प्लास्टिकच्या खुर्च्या हव्या आहेत", "Marathi", "Marathi"),
        ("मुझे 50 प्लास्टिक की कुर्सियाँ चाहिए", "English", "Hindi"),
        ("I need 50 plastic chairs", "Marathi", "English"),
    ],
)
def test_the_request_shows_its_own_language(words, guess, language):
    assert language_of_request(words, guess) == language


def test_a_translation_may_never_change_a_number(guard):
    said = {}

    def handle(request):
        said.update(json.loads(request.content))
        return httpx.Response(200, json={"request_id": "r", **answer, "source_language_code": "x"})

    translate = SarvamTranslate(client_that(handle), guard)
    english = "The best offer is ₹34,000 by 27 December."
    answer = {"translated_text": "சிறந்த விலை ₹34000, டிசம்பர் 27க்குள்."}
    assert "34000" in translate.from_english(english, "Tamil")
    assert said["model"] == "sarvam-translate:v1" and said["target_language_code"] == "ta-IN"
    answer = {"translated_text": "சிறந்த விலை ₹3400, டிசம்பர் 27க்குள்."}
    with pytest.raises(NumbersChanged):
        translate.from_english(english, "Tamil")
    assert numbers_in("௬௮௦ और ६८०") == ["680", "680"]


def test_a_translation_may_never_change_a_name(guard):
    sent = []

    def handle(request):
        sent.append(json.loads(request.content)["input"])
        return httpx.Response(200, json={"request_id": "r", **answer, "source_language_code": "x"})

    translate = SarvamTranslate(client_that(handle), guard)
    names = ["Sharma", "Sharma Store 24", "City"]
    english = "Best: Sharma Store 24, ₹680. Sharma was busy."
    answer = {"translated_text": "@1 இலிருந்து ₹680. @2 பிஸி."}
    shown = translate.from_english(english, "Tamil", names)
    assert sent == ["Best: @1, ₹680. @2 was busy."]
    assert shown == "Sharma Store 24 இலிருந்து ₹680. Sharma பிஸி."
    for wrong in ("@1 ₹680. @1 பிஸி.", "@1 ₹680. 2 பிஸி.", "₹680."):
        answer = {"translated_text": wrong}
        with pytest.raises(NumbersChanged):
            translate.from_english(english, "Tamil", names)


def test_a_lost_number_is_tried_again_in_parts(guard):
    sent = []

    def handle(request):
        sent.append(one := json.loads(request.content)["input"])
        text = "ভালো।" if "40" in one and "650" in one else f"({one})"
        return httpx.Response(
            200, json={"request_id": "r", "translated_text": text, "source_language_code": "x"}
        )

    translate = SarvamTranslate(client_that(handle), guard)
    english = "I am on it: 40 chairs, at most ₹650. I will tell you."
    assert translate.from_english(english, "Bengali") == (
        "(I am on it: 40 chairs,) (at most ₹650.) (I will tell you.)"
    )
    assert len(sent) == 5


@pytest.mark.parametrize("works", [True, False])
def test_the_report_is_translated_or_stays_in_english(web, works):  # noqa: F811
    def from_english(text, language, names):
        if not works:
            raise NumbersChanged
        return f"{language}: {text}"

    web.manager._translator = SimpleNamespace(from_english=from_english)
    task = start(web, {**CARD, "user_language": "Tamil"})
    web.manager.wait(task)
    shown = web.get(f"/api/tasks/{task}").json()
    assert shown["report"].startswith("Tamil: The best" if works else "The best offer")
    assert shown["report_language"] == ("ta-IN" if works else "en-IN")
    assert shown["state"] == "AwaitingDealApproval"

    spoken = {}
    web.app.state.speech = SimpleNamespace(speak=lambda text, **how: spoken.update(how) or b"RIFF")
    assert web.post(f"/api/tasks/{task}/speak").status_code == 200
    assert spoken["speaker"] == LANGUAGES["Tamil" if works else "English"].voice


def test_a_cancelled_task_stays_cancelled_while_its_report_is_translated(web, db):  # noqa: F811
    def from_english(text, language, names):
        db.execute("UPDATE tasks SET state = 'Cancelled'")
        return text

    web.manager._translator = SimpleNamespace(from_english=from_english)
    task = start(web, {**CARD, "user_language": "Tamil"})
    web.manager.wait(task)
    shown = web.get(f"/api/tasks/{task}").json()
    assert shown["state"] == "Cancelled" and shown["report"] is None


def paper_job(statuses, blocks):
    seen = []

    def handle(request):
        seen.append(request)
        usage = {"pages_total": 1}
        if request.url.path.endswith("/parse"):
            return httpx.Response(201, json={"job_id": "j", "status": "pending", "run_id": "r"})
        if request.url.path.endswith("/status"):
            status = {"job_id": "j", "status": statuses.pop(0), "usage": usage}
            return httpx.Response(200, json={**status, "created_at": "x", "updated_at": "x"})
        pages = [{"page_num": 1, "blocks": blocks}]
        found = {"type": "digitise", "job_id": "j", "status": "completed", "usage": usage}
        return httpx.Response(200, json={**found, "documents": [{"pages": pages}]})

    return client_that(handle), seen


def test_a_photo_is_read_in_order_with_its_table(guard):
    table = "<table><tr><th>Item</th><th>Rate</th></tr><tr><td>Chair</td><td>720</td></tr></table>"
    client, seen = paper_job(
        ["running", "completed"],
        [{"text": table, "reading_order": 2}, {"text": "Gupta &amp; Sons", "reading_order": 1}],
    )
    waits = []
    assert SarvamDocuments(client, guard, waits.append).read(PHOTO) == (
        "Gupta & Sons\nItem | Rate\nChair | 720"
    )
    assert len(seen) == 4 and len(waits) == 1
    assert guard.spent_today_paise() == 50


def test_bad_papers_are_refused_before_anything_is_paid(guard):
    client, seen = paper_job([], [])
    reader = SarvamDocuments(client, guard)
    long = PdfWriter()
    for _ in range(documents.MAX_PAGES + 1):
        long.add_blank_page(100, 100)
    pages = io.BytesIO()
    long.write(pages)
    too_big = PHOTO + b"x" * documents.MAX_BYTES
    for bad in (b"MZ program", b"%PDF-junk", pages.getvalue(), too_big):
        with pytest.raises(DocumentProblem):
            reader.read(bad)
    guard._settings.session_budget_rupees = 0
    with pytest.raises(BudgetReached):
        reader.read(PHOTO)
    assert not seen


@pytest.mark.parametrize("status", ["failed", "running"])
def test_a_paper_that_cannot_be_read_says_so(guard, status):
    client, _ = paper_job([status] * 100, [])
    with pytest.raises(DocumentProblem):
        SarvamDocuments(client, guard, lambda seconds: None).read(PHOTO)


def test_private_details_on_a_bill_never_become_facts():
    facts = [
        "White, with arms",
        "Phone 98290 12345",
        "Rate ₹720",
        "GSTIN 08ABCDE1234F1Z5",
        "720 each",
        "It may be available in various colors.",
    ]
    read = {**READ, "max_price_rupees": 720, "shareable_facts": facts}
    model = SimpleNamespace(answer=lambda *a, **k: json.dumps(read))
    card = make_plan(model, BILL, TODAY, paper=True)
    assert card.shareable_facts == ["White, with arms"]
    assert card.max_price_rupees and card.missing == ["needed_by"]


def test_a_price_that_is_not_on_the_bill_is_left_empty():
    model = SimpleNamespace(answer=lambda *a, **k: json.dumps({**READ, "max_price_rupees": 700}))
    assert make_plan(model, BILL, TODAY, paper=True).max_price_rupees is None


def test_a_bill_becomes_a_plan(web):  # noqa: F811
    read = json.dumps({**READ, "max_price_rupees": 720})
    web.app.state.llm = SimpleNamespace(answer=lambda *a, **k: read)
    web.app.state.documents = SimpleNamespace(read=lambda content: BILL)
    plan = web.post("/api/document", files={"file": ("bill.jpg", PHOTO)}).json()
    assert (plan["quantity"], plan["max_price_rupees"]) == (50, "720")

    def fail(content):
        raise DocumentProblem("Use a photo (JPG or PNG) or a PDF.")

    web.app.state.documents = SimpleNamespace(read=fail)
    refused = web.post("/api/document", files={"file": ("bill.exe", b"MZ")})
    assert refused.status_code == 422 and "photo" in refused.json()["detail"]


def test_every_language_can_be_checked_with_sarvam():
    assert REQUESTS.keys() == LANGUAGES.keys()
    for language, words in REQUESTS.items():
        assert language_of_request(words, language) == language
        plan = {**READ, "needed_by": "2027-01-05", "user_language": language}
        model = SimpleNamespace(answer=lambda *a, plan=plan, **k: json.dumps(plan))
        assert wrong_in(make_plan(model, words, TODAY), language) == []


@pytest.mark.parametrize(
    ("words", "limit"),
    [
        ("पंखा दुरुस्त करून द्या, 700 रुपयांपेक्षा जास्त नको", "700"),
        ("மின்விசிறியை சரி செய்யுங்கள், 1,200 ரூபாய்க்குள்", "1,200"),
        ("Repair my fan. The last one took ₹500, now at most 700 rupees", None),
        ("Repair my fan within 3 days", None),
    ],
)
def test_the_limit_of_a_repair_is_found_even_if_the_model_misses_it(words, limit):
    read = {**READ, "job": "repair", "max_price_rupees": None}
    model = SimpleNamespace(answer=lambda *a, **k: json.dumps(read))
    found = make_plan(model, words, TODAY).max_price_rupees
    assert (found or "").replace(",", "") == (limit or "").replace(",", "")


def test_a_date_is_found_in_every_language():
    today = date(2026, 12, 26)
    for language, words in REQUESTS.items():
        assert day_named(words, today) == date(2027, 1, 5), language


@pytest.mark.parametrize(
    ("words", "day"),
    [
        ("আমার 30শে ডিসেম্বর এর মধ্যে 50টা চেয়ার দরকার", date(2026, 12, 30)),
        ("आमच्याकडे 30 डिसेंबरपर्यंत पोहोचवा", date(2026, 12, 30)),
        ("ಡಿಸೆಂಬರ್ 30ರ ಒಳಗೆ 50 ಕುರ್ಚಿಗಳು", date(2026, 12, 30)),
        ("I may need 50 chairs", None),
        ("मुझे 5 में से 3 चाहिए", None),
        ("between 3 January and 5 January", None),
        ("by January 50 chairs", None),
        ("by 31 February", None),
    ],
)
def test_only_one_clear_date_counts(words, day):
    assert day_named(words, date(2026, 12, 26)) == day


@pytest.mark.parametrize("guess", [None, "2026-01-05"])
def test_the_plan_keeps_a_day_that_the_model_missed(guess):
    card = {"job": "buy", "item": "plastic chairs", "quantity": 50, "needed_by": guess}
    card |= {"max_price_rupees": 700, "user_language": "Bengali", "shareable_facts": []}
    llm = SimpleNamespace(answer=lambda *_, **__: json.dumps(card))
    plan = make_plan(llm, REQUESTS["Bengali"], date(2026, 12, 26))
    assert plan.needed_by == date(2027, 1, 5) and not plan.missing


@pytest.mark.parametrize(
    "friday",
    [
        "मला शुक्रवारपर्यंत खुर्च्या हव्या आहेत",
        "আমার শুক্রবারের মধ্যে চেয়ার দরকার",
        "મારે શુક્રવાર સુધીમાં ખુરશી જોઈએ છે",
        "ನನಗೆ ಶುಕ್ರವಾರದೊಳಗೆ ಕುರ್ಚಿಗಳು ಬೇಕು",
        "എനിക്ക് വെള്ളിയാഴ്ചയ്ക്കകം കസേരകൾ വേണം",
        "ମୋର ଶୁକ୍ରବାର ସୁଦ୍ଧା ଚେୟାର ଦରକାର",
        "ਮੈਨੂੰ ਸ਼ੁੱਕਰਵਾਰ ਤੱਕ ਕੁਰਸੀਆਂ ਚਾਹੀਦੀਆਂ ਹਨ",
        "எனக்கு வெள்ளிக்கிழமைக்குள் நாற்காலிகள் வேண்டும்",
        "నాకు శుక్రవారం లోపు కుర్చీలు కావాలి",
    ],
)
def test_friday_is_understood_in_every_language(friday):
    assert weekday_named(friday, date(2026, 12, 28)) == date(2027, 1, 1)
    # The model may miss the day, or count wrongly.
    for guess in (None, "2027-01-02"):
        read = json.dumps({**READ, "needed_by": guess})
        model = SimpleNamespace(answer=lambda *a, read=read, **k: read)
        assert make_plan(model, friday, date(2026, 12, 28)).needed_by == date(2027, 1, 1)


def test_two_weekdays_are_not_guessed():
    assert weekday_named("शुक्रवार किंवा सोमवार", date(2026, 12, 28)) is None


@pytest.mark.parametrize(
    ("language", "translated", "said"),
    [
        ("Marathi", "मी ते करतो. निकाल आल्यावर सांगेन.", "मी ते करते. निकाल आल्यावर सांगेन."),
        ("Marathi", "मी आता करतो आहे. तो येतो.", "मी आता करते आहे. तो येतो."),
        ("Marathi", "मी चार जणांशी बोललो.", "मी चार जणांशी बोलले."),
        ("Marathi", "मी 50 किलो मागतो.", "मी 50 किलो मागते."),
        ("Gujarati", "હું હજી કામ કરી રહ્યો છું.", "હું હજી કામ કરી રહી છું."),
        ("Punjabi", "ਮੈਂ ਕੰਮ ਕਰ ਰਿਹਾ ਹਾਂ।", "ਮੈਂ ਕੰਮ ਕਰ ਰਿਹਾ ਹਾਂ।"),
    ],
)
def test_a_translation_fits_the_voice(language, translated, said):
    assert as_a_woman(translated, language) == said


def test_the_amount_on_a_bill_is_not_the_price_of_one():
    """From a live try: 40 chairs at 620, amount 24,800."""
    bill = "SHOP, Baner, Pune. Item Qty Rate Amount. Chair 40 620 24,800. TOTAL Rs 25,300"
    for read_price in (24800, 620):
        read = {**READ, "quantity": 40, "max_price_rupees": read_price, "place": "Baner, Pune"}
        model = SimpleNamespace(answer=lambda *a, read=read, **k: json.dumps(read))
        card = make_plan(model, bill, TODAY, paper=True)
        assert (card.max_price_rupees, card.place) == ("620", "Baner, Pune")
