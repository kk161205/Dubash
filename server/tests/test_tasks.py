"""The user's side: request, plan, conversations, report and both approvals."""

import io
import json
import threading
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from dubash.clock import now, to_text
from dubash.conversations.manager import ConversationManager
from dubash.db import create_tables, new_id
from dubash.desk.terms import Terms
from dubash.main import create_app
from dubash.memory import find_or_add, remember
from dubash.money import with_commas
from dubash.planner.days import day_within
from dubash.planner.files import FileProblem, read_suppliers
from dubash.planner.plan import PlanFailed, make_plan
from dubash.reporter.report import CALL_AGAIN, gather_facts, write_report

TODAY = date(2026, 12, 25)
READ = {
    "item": "plastic chairs",
    "quantity": 50,
    "needed_by": "2027-01-01",
    "max_price_rupees": 700,
    "user_language": "Hindi",
    "shareable_facts": ["Deliver to the shop", "The budget is 700"],
}


def reply(text, **calls):
    return SimpleNamespace(
        content=text,
        tool_calls=[
            SimpleNamespace(
                id=name, function=SimpleNamespace(name=name, arguments=json.dumps(values))
            )
            for name, values in calls.items()
        ],
    )


SHOP_SAYS = "हाँ, सही है। जीएसटी और डिलीवरी शामिल है। वारंटी 6 महीने की है। यह आख़िरी दाम है।"


class Scripted:
    """Plays every part. Dubash takes the first price and repeats it."""

    def __init__(self, price=680, confirm_price=680):
        self.price, self.confirm_price = price, confirm_price
        self.lock = threading.Lock()
        self.active = self.most_active = 0
        self.gate = None

    def answer(self, messages, **options):
        system = messages[0]["content"]
        if system.startswith("Read a request"):
            return json.dumps(READ)
        if system.startswith("You know what things cost"):
            self.priced = messages[1]["content"]
            return json.dumps({"like": "it", "one_low": 650, "one_high": 750})
        changed = "you still stand by it" in system and self.confirm_price != self.price
        say = "नहीं, अब डिलीवरी अलग से लगेगी।" if changed else SHOP_SAYS
        return json.dumps({"say": say, "goodbye": False})

    def chat(self, messages, **options):
        if self.gate:
            with self.lock:
                self.active += 1
                self.most_active = max(self.most_active, self.active)
            self.gate.wait(5)
            with self.lock:
                self.active -= 1
        confirming = "has approved their offer" in messages[0]["content"]
        done = [m["tool_calls"][0]["id"] for m in messages if m.get("tool_calls")]
        spoken = sum(m["role"] == "user" for m in messages)
        terms = {"quantity": 50, "delivery_date": "2026-12-30"}
        terms |= {} if confirming else {"gst": "included", "delivery": "included"}
        if spoken == 1:
            return reply("Namaste, I am an AI and this is recorded.")
        if confirming:
            if not done:
                return reply(None, confirm_terms={**terms, "price_rupees": self.confirm_price})
        elif len(done) < 2:
            if messages[-1]["role"] == "tool":
                return reply("Is that right?")
            offer = {**terms, "price_rupees": self.price, "confirmed": bool(done), "final": True}
            return reply(None, record_offer=offer)
        if "finish_conversation" in done:
            return reply("Thank you.")
        return reply(None, finish_conversation={"outcome": "offer"})


CARD = {
    "user_name": "Asha",
    "user_language": "English",
    "item": "plastic chairs",
    "quantity": 50,
    "needed_by": "2027-01-01",
    "max_price_rupees": "700",
    "suppliers": [{"name": f"Shop {letter}", "language": "Hindi"} for letter in "ABCD"],
}


@pytest.fixture
def web(settings, db, monkeypatch):
    # The scripted Dubash speaks for itself, as it does by voice, and repeats its own price.
    monkeypatch.setattr("dubash.api.tools.ready_words", lambda *_: None)
    app = create_app(settings)
    llm = Scripted()
    app.state.llm, app.state.speech = llm, object()
    app.state.manager = ConversationManager(
        settings, app.state.guard, llm, object(), head_start_seconds=0.1, today=lambda: TODAY
    )
    with TestClient(app, "http://localhost") as client:
        client.llm, client.manager = llm, app.state.manager
        yield client


def start(web, card=CARD) -> str:
    task = web.post("/api/tasks", json=card).json()["id"]
    assert web.post(f"/api/tasks/{task}/approve-plan", json={}).status_code == 200
    return task


def test_from_request_to_agreed_deal(web, db):
    plan = web.post("/api/plan", json={"text": "50 chairs, 700 tak"}).json()
    assert plan["max_price_rupees"] == "700" and plan["missing"] == []
    assert plan["shareable_facts"] == ["Deliver to the shop"]

    task = start(web)
    web.manager.wait(task)
    seen = web.get(f"/api/tasks/{task}").json()
    assert seen["state"] == "AwaitingDealApproval"
    assert [c["outcome"] for c in seen["conversations"]] == ["offer"] * 4
    assert len(seen["good_offers"]) == 4
    assert "₹680" in seen["report"]
    assert db.execute("SELECT COUNT(*) FROM approvals").fetchone()[0] == 0

    offer = seen["good_offers"][0]
    assert web.post(f"/api/offers/{offer}/approve").status_code == 200
    web.manager.wait(task)
    assert web.get(f"/api/tasks/{task}").json()["state"] == "Agreed"
    assert web.post(f"/api/offers/{offer}/approve").status_code == 409


REPAIR = {
    **{name: value for name, value in CARD.items() if name != "quantity"},
    "job": "repair",
    "item": "the repair of a ceiling fan",
    "quantity": 7,
    "shareable_facts": ["It turns slowly"],
}


def test_a_repair_is_one_job_with_a_visit(web, db):
    task = start(web, REPAIR)
    web.manager.wait(task)
    shown = web.get(f"/api/tasks/{task}").json()
    assert (shown["job"], shown["quantity"], shown["state"]) == (
        "repair",
        1,
        "AwaitingDealApproval",
    )
    assert "₹680 for the whole job, with a visit on 30 December" in shown["report"]
    assert "Nothing is booked yet" in shown["report"]
    cards = [row[0] for row in db.execute("SELECT card_id FROM task_contacts ORDER BY position")]
    assert cards == ["repair_1", "repair_2", "repair_3", "repair_4"]
    offer = shown["good_offers"][0]
    assert web.post(f"/api/offers/{offer}/approve", json={}).status_code == 200
    web.manager.wait(task)
    assert web.get(f"/api/tasks/{task}").json()["state"] == "Agreed"


def test_old_databases_get_the_new_column(settings, db):
    db.execute("DROP TABLE tasks")
    db.execute("CREATE TABLE tasks (id TEXT PRIMARY KEY)")
    db.execute("INSERT INTO tasks VALUES ('old')")
    for _ in range(2):
        create_tables(settings.database_path)
    assert db.execute("SELECT job FROM tasks").fetchone()[0] == "buy"


def test_changed_terms_return_to_the_user(web):
    web.llm.confirm_price = 690
    task = start(web)
    web.manager.wait(task)
    offer = web.get(f"/api/tasks/{task}").json()["good_offers"][0]
    web.post(f"/api/offers/{offer}/approve")
    web.manager.wait(task)
    seen = web.get(f"/api/tasks/{task}").json()
    assert seen["state"] == "AwaitingDealApproval" and offer not in seen["good_offers"]


def test_too_expensive_is_not_a_good_offer(web):
    web.llm.price = 720
    task = start(web)
    web.manager.wait(task)
    seen = web.get(f"/api/tasks/{task}").json()
    assert seen["state"] == "NoGoodOffer" and seen["good_offers"] == []
    assert seen["closest_offer"]
    assert web.post(f"/api/offers/{seen['closest_offer']}/approve").status_code == 409


def test_four_run_together_and_cancel_stops_them(web):
    web.llm.gate = threading.Event()
    task = start(web)
    for _ in range(100):
        if web.llm.most_active == 4:
            break
        threading.Event().wait(0.05)
    assert web.llm.most_active == 4
    assert web.post(f"/api/tasks/{task}/cancel").status_code == 200
    web.llm.gate.set()
    web.manager.wait(task)
    seen = web.get(f"/api/tasks/{task}").json()
    assert seen["state"] == "Cancelled" and seen["report"] is None
    assert {c["state"] for c in seen["conversations"]} == {"interrupted"}


def test_one_failure_does_not_stop_the_others(web, monkeypatch):
    from dubash.conversations import manager

    real = manager.load_card
    monkeypatch.setattr(
        manager,
        "load_card",
        lambda name, again: real("missing" if name == "supplier_1" else name, again),
    )
    task = start(web)
    web.manager.wait(task)
    seen = web.get(f"/api/tasks/{task}").json()
    assert seen["conversations"][0]["problem"] and len(seen["good_offers"]) == 3


def test_refused_requests(web, api):
    assert web.post("/api/tasks/none/approve-plan", json={}).status_code == 409
    for change in (
        {"max_price_rupees": "about 700"},
        {"shareable_facts": ["My limit is ₹700"]},
        {"suppliers": [{"name": "Shop"}, {"name": " shop"}]},
        {"suppliers": []},
        {"quantity": 0},
    ):
        assert web.post("/api/tasks", json={**CARD, **change}).status_code == 422, change
    task = web.post("/api/tasks", json=CARD).json()["id"]
    voice = web.post(f"/api/tasks/{task}/approve-plan", json={"session_type": "voice"})
    assert voice.status_code == 409 and "Live voice is off" in voice.json()["detail"]
    # Without a key nothing starts, and the task is unchanged.
    assert api.post(f"/api/tasks/{task}/approve-plan", json={}).status_code == 409
    assert web.get(f"/api/tasks/{task}").json()["state"] == "AwaitingPlanApproval"


def test_only_this_computer_reaches_the_web_endpoints(web):
    for headers in ({"Host": "abc.trycloudflare.com"}, {"Origin": "https://evil.example"}):
        assert web.get("/api/health", headers=headers).status_code == 403
        assert web.post("/api/plan", json={"text": "x"}, headers=headers).status_code == 403
    assert web.get("/api/health", headers={"Origin": "http://localhost:5173"}).status_code == 200


def test_there_are_no_public_api_pages(web):
    assert [web.get(page).status_code for page in ("/docs", "/redoc", "/openapi.json")] == [404] * 3


def test_restart_leaves_nothing_running(settings, db, task, new_talk):
    new_talk("Shop")
    ConversationManager(settings, None, None, None).recover()
    assert db.execute("SELECT state FROM conversations").fetchone()[0] == "interrupted"
    assert db.execute("SELECT state FROM tasks").fetchone()[0] == "NoGoodOffer"


def excel(*rows) -> bytes:
    book = Workbook()
    for row in rows:
        book.active.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def test_reads_supplier_files(web):
    content = excel(
        ["My list"],
        ["No", "Supplier Name", "Language"],
        [1, "Shop A", "hindi"],
        [2, None],
        [3, "B"],
    )
    rows = read_suppliers("list.XLSX", content)
    assert [(row.name, row.language) for row in rows] == [("Shop A", "Hindi"), ("B", None)]
    assert read_suppliers("a.csv", "नाम\nराम\n".encode())[0].name == "राम"
    for name, bad in (("a.xlsx", b"junk"), ("a.csv", b"x\n1"), ("a.pdf", b""), ("a.csv", b"name")):
        with pytest.raises(FileProblem):
            read_suppliers(name, bad)
    got = web.post("/api/files", files={"file": ("list.xlsx", content)}).json()
    assert got["left_out"] == 0 and len(got["suppliers"]) == 2


def test_planner_never_guesses():
    class Model:
        def __init__(self, text):
            self.text = text

        def answer(self, messages, **options):
            return self.text

    late = {**READ, "needed_by": "2020-01-01", "quantity": None, "max_price_rupees": None}
    card = make_plan(Model(json.dumps(late)), "chairs", TODAY)
    assert card.missing == ["quantity", "needed_by", "max_price_rupees"]
    with pytest.raises(PlanFailed):
        make_plan(Model("not json"), "chairs", TODAY)


def test_memory_learns_the_language(db, new_talk):
    talk = new_talk("Shop A")
    db.execute(
        "INSERT INTO turns (id, conversation_id, speaker, language, text, heard_text,"
        " start_ms, end_ms, interrupted) VALUES (?, ?, 'supplier', 'English', 'Hi', 'Hi', 0, 1, 0)",
        (new_id("turn"), talk),
    )
    remember(db, talk)
    contact = find_or_add(db, "shop a", "Hindi")
    row = db.execute("SELECT * FROM contacts WHERE id = ?", (contact,)).fetchone()
    assert row["preferred_language"] == "English" and row["last_spoken_at"]


def test_the_report_shows_an_offer_above_the_limit(db, task, new_talk, confirmed_offer):
    talk = new_talk("Supplier 3")
    confirmed_offer(talk, 760)
    db.execute("UPDATE conversations SET outcome = 'no_offer', state = 'finished'")
    [fact] = gather_facts(db, task)["suppliers"]
    assert fact["result"] == "gave an offer above the limit" and "760" in fact["price"]


@pytest.mark.parametrize(
    ("words", "day"),
    [
        ("50 कुर्सियाँ चाहिए, एक हफ़्ते के अंदर", date(2027, 1, 1)),
        ("50 कुर्सियाँ एक हफ्ते में", date(2027, 1, 1)),
        ("Asha ke liye 50 chairs, do hafte mein", date(2027, 1, 8)),
        ("50 chairs within a week", date(2027, 1, 1)),
        ("50 chairs in 5 days", date(2026, 12, 30)),
        ("पाँच दिन के भीतर भेज दो", date(2026, 12, 30)),
        ("50 chairs by Friday", date(2027, 1, 1)),
        ("50 कुर्सियाँ मंगलवार तक", date(2026, 12, 29)),
        ("50 chairs by 5 January", None),
        ("पचास कुर्सियाँ दुकान में", None),
    ],
)
def test_within_a_week_is_counted_in_code(words, day):
    assert day_within(words, date(2026, 12, 25)) == day


def test_the_report_mentions_everyone():
    facts = {
        "best offer": {
            "name": "Shop A",
            "price": "₹650",
            "total": "₹32,500",
            "delivery": "28 December",
            "terms": Terms(gst="included", delivery="included"),
        },
        "passed over": {
            "name": "Shop B",
            "price": "₹600",
            "in the end": "₹708",
            "problems": [],
        },
        "suppliers": [
            {"name": "Shop A", "result": "gave an offer", "price": "₹650 for each piece"},
            {
                "name": "Shop B",
                "result": "gave an offer above the limit",
                "price": "₹760 for each",
                "delivery": "29 December",
            },
            {"name": "Shop C", "result": "was busy", CALL_AGAIN: "26 December, 11:00 am"},
        ],
    }
    english = write_report(facts, "English")
    assert "₹650 each with GST and delivery, ₹32,500 in all" in english
    assert "Shop B said ₹600, but with everything that is ₹708." in english
    assert "Shop C was busy. I will call again at 26 December, 11:00 am." in english
    hindi = write_report(facts, "Hindi")
    assert "जीएसटी और डिलीवरी के साथ" in hindi and "₹708 पड़ता है" in hindi
    assert "Shop C के पास समय नहीं था।" in hindi


def test_an_unconfirmed_price_is_not_called_no_price(
    db, task, new_talk, say_offer, confirmed_offer
):
    """From the website: the screen showed ₹91, and the report said "gave no price"."""
    confirmed_offer(new_talk("Supplier 1"), 650)
    say_offer(new_talk("Supplier 2"), 910)
    db.execute("UPDATE conversations SET state = 'finished', outcome = 'no_offer'")
    facts = gather_facts(db, task)
    assert "Supplier 2 said ₹910 but did not confirm it." in write_report(facts, "English")
    assert "Supplier 2 ने ₹910 कहा, पर उसे पक्का नहीं किया।" in write_report(facts, "Hindi")


def test_large_amounts_have_commas():
    assert [with_commas(paise) for paise in (65000, 3250000, 12345600)] == [
        "650",
        "32,500",
        "1,23,456",
    ]


def test_dubash_calls_again_on_its_own(web, db):
    task = start(web)
    web.manager.wait(task)
    seen = web.get(f"/api/tasks/{task}").json()
    supplier = seen["conversations"][3]
    contact = db.execute(
        "SELECT contact_id FROM conversations WHERE id = ?", (supplier["id"],)
    ).fetchone()[0]
    db.execute(
        "INSERT INTO follow_ups (id, task_id, contact_id, session_type, due_at)"
        " VALUES ('f', ?, ?, 'text', ?)",
        (task, contact, to_text(now())),
    )
    assert web.get(f"/api/tasks/{task}").json()["follow_ups"][0]["state"] == "waiting"
    web.llm.price = 640
    web.manager.follow_up()
    web.manager.wait(task)
    seen = web.get(f"/api/tasks/{task}").json()
    assert seen["state"] == "AwaitingDealApproval" and seen["follow_ups"] == []
    assert len(seen["conversations"]) == 5
    assert "₹640" in seen["report"] and seen["report"].count(supplier["supplier"]) == 1
    # Nothing is due any more.
    web.manager.follow_up()
    assert len(web.get(f"/api/tasks/{task}").json()["conversations"]) == 5


def test_on_the_website_a_busy_supplier_is_called_back_meanwhile(web, settings, monkeypatch):
    """One result, and not a first one without the supplier and a second one after it."""
    from dubash.conversations import manager

    settings.public_demo = True
    monkeypatch.setattr(manager, "PRACTICE_BREAK", timedelta(seconds=0.1))
    promised = []

    def promise(db, conversation):
        row = db.execute("SELECT * FROM conversations WHERE id = ?", (conversation,)).fetchone()
        if not promised:
            promised.append(row["contact_id"])
            db.execute(
                "INSERT INTO follow_ups (id, task_id, contact_id, session_type, due_at)"
                " VALUES ('f', ?, ?, 'text', ?)",
                (row["task_id"], row["contact_id"], to_text(now() + timedelta(minutes=5))),
            )

    monkeypatch.setattr(manager, "keep_promise", promise)
    task = start(web)
    web.manager.wait(task)
    seen = web.get(f"/api/tasks/{task}").json()
    assert len(seen["conversations"]) == 5 and seen["follow_ups"] == []
    assert seen["state"] == "AwaitingDealApproval" and seen["report"]


def test_a_voice_follow_up_is_missed_while_voice_is_off(web, db):
    task = start(web)
    web.manager.wait(task)
    contact = db.execute("SELECT contact_id FROM conversations").fetchone()[0]
    db.execute(
        "INSERT INTO follow_ups (id, task_id, contact_id, session_type, due_at)"
        " VALUES ('f', ?, ?, 'voice', ?)",
        (task, contact, to_text(now())),
    )
    web.manager.follow_up()
    assert web.get(f"/api/tasks/{task}").json()["follow_ups"][0]["state"] == "missed"


def test_every_price_of_a_supplier_is_shown_in_order(web, db):
    task = start(web)
    web.manager.wait(task)
    talk = web.get(f"/api/tasks/{task}").json()["conversations"][0]
    assert talk["prices"] == [68000]
    # The second of these changed only the day.
    for name, day in (("later", "2030-01-02"), ("latest", "2030-01-03")):
        db.execute(
            "INSERT INTO offers (id, conversation_id, price_paise, delivery_date, valid,"
            " created_at) VALUES (?, ?, 66000, ?, 0, ?)",
            (name, talk["id"], day, to_text(now())),
        )
    talk = web.get(f"/api/tasks/{task}").json()["conversations"][0]
    assert talk["prices"] == [68000, 66000]


def test_the_moment_a_price_was_said_can_be_heard(web, db, settings):
    task = start(web)
    web.manager.wait(task)
    talk = web.get(f"/api/tasks/{task}").json()["conversations"][0]
    assert talk["offer"]["price_paise"] == 68000 and talk["proof"] is None

    db.execute("DELETE FROM turns WHERE conversation_id = ?", (talk["id"],))
    for speaker, words, begin in (
        ("supplier", "एक का दाम ₹720 है।", 5000),
        ("dubash", "₹680 हो पाएगा?", 9000),
        ("supplier", "चलिए, छह सौ अस्सी रुपये, आख़िरी दाम।", 12000),
        ("dubash", "तो ₹680, सही है?", 16000),
        ("supplier", "हाँ जी, सही है।", 19000),
    ):
        db.execute(
            "INSERT INTO turns (id, conversation_id, speaker, text, heard_text, start_ms, end_ms)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (new_id("turn"), talk["id"], speaker, words, words, begin, begin + 3000),
        )
    db.execute("UPDATE conversations SET recording_path = 'recordings/a.wav'")
    proof = web.get(f"/api/tasks/{task}").json()["conversations"][0]["proof"]
    assert (proof["from_seconds"], proof["to_seconds"]) == (11.7, 15.3)

    sound = settings.data_path / "recordings" / "a.wav"
    sound.parent.mkdir(exist_ok=True)
    sound.write_bytes(b"0123456789")
    part = web.get(f"/api/conversations/{talk['id']}/recording", headers={"Range": "bytes=2-4"})
    # The browser jumps to the moment, so it must be able to ask for a part of the file.
    assert (part.status_code, part.content) == (206, b"234")


def test_a_supplier_who_was_called_again_can_be_confirmed(web, db, monkeypatch):
    """From a real run: the supplier was "busy" again when Dubash came back to confirm."""
    from dubash.conversations import manager

    task = start(web)
    web.manager.wait(task)
    seen = web.get(f"/api/tasks/{task}").json()
    contact = db.execute(
        "SELECT contact_id FROM conversations WHERE id = ?", (seen["conversations"][3]["id"],)
    ).fetchone()[0]
    db.execute(
        "INSERT INTO follow_ups (id, task_id, contact_id, session_type, due_at)"
        " VALUES ('f', ?, ?, 'text', ?)",
        (task, contact, to_text(now())),
    )
    web.llm.price = web.llm.confirm_price = 640
    web.manager.follow_up()
    web.manager.wait(task)
    real, loaded = manager.load_card, []
    monkeypatch.setattr(
        manager, "load_card", lambda name, again: loaded.append((name, again)) or real(name, again)
    )
    best = web.get(f"/api/tasks/{task}").json()["good_offers"][0]
    web.post(f"/api/offers/{best}/approve")
    web.manager.wait(task)
    assert loaded == [("supplier_4", True)]
    assert web.get(f"/api/tasks/{task}").json()["state"] == "Agreed"


def test_the_pages_answer_this_computer_only(settings, tmp_path, monkeypatch):
    """While a voice conversation runs, its tools address is public. The pages are not."""
    (tmp_path / "pages").mkdir()
    (tmp_path / "pages" / "index.html").write_text("Dubash")
    monkeypatch.setattr("dubash.main.WEB", tmp_path / "pages")
    app = create_app(settings)
    assert TestClient(app, "http://localhost").get("/").text == "Dubash"
    assert TestClient(app, "https://public.example").get("/").status_code == 404
    settings.public_demo = True
    assert TestClient(create_app(settings), "https://public.example").get("/").text == "Dubash"
