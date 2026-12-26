"""One call to a real phone. Sarvam is replaced by a fake, and nobody is ever called here."""

import json
import urllib.error
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from dubash.clock import INDIA
from dubash.conversations.manager import ConversationManager
from dubash.credits import BudgetReached, CreditGuard, NotConnected
from dubash.main import create_app
from dubash.memory import find_or_add, find_or_add_shop
from dubash.voice_agents.real_call import CallRefused, RealCall, approve_call, call_token

PHONE = "+919829012345"
NOON = datetime(2026, 12, 27, 12, tzinfo=INDIA)
WORDS = {
    "messages": [
        {"role": "assistant", "content": "मैं दुभाष, AI असिस्टेंट हूँ। कॉल रिकॉर्ड हो रही है।"},
        {"role": "user", "content": "720 रुपये।"},
    ]
}


class Sarvam:
    """Places the call, and lets the server hear at once how it ended."""

    def __init__(self, api, address_ends="connected", refuses=None):
        self.api, self.ends, self.refuses, self.sent = api, address_ends, refuses, []

    def __call__(self, method, path, body=None):
        self.sent.append((method, path, body))
        if method == "POST":
            if self.refuses:
                raise self.refuses
            url = body["webhook_config"]["url"].removeprefix("https://tools.example")
            ended = {"status": self.ends, "duration": 61, "interaction_id": "int_1"}
            assert self.api.post(url, json=ended).status_code == 200
            return b'{"attempt_id": "att_1"}'
        return json.dumps(WORDS).encode() if "/transcripts/" in path else b"RIFF"


@pytest.fixture
def ready(settings):
    settings.real_calls_enabled = settings.live_voice_enabled = True
    for name in (
        "sarvam_org_id",
        "sarvam_workspace_id",
        "sarvam_app_id",
        "sarvam_phone_connection_id",
        "sarvam_phone_number",
    ):
        setattr(settings, name, name)
    settings.sarvam_app_version = 8
    settings.public_base_url = "https://tools.example/"
    settings.sarvam_voice_agents_api_key = SecretStr("k")
    return settings


@pytest.fixture
def call(ready, new_talk):
    talk = new_talk("Real Shop")

    def make(sarvam, moment=NOON):
        guard = CreditGuard(ready.database_path, ready)
        return RealCall(
            ready, guard, talk, send=sarvam, sleep=lambda _: None, moment=lambda: moment
        )

    make.talk = talk
    return make


def cost(db):
    return db.execute("SELECT SUM(estimated_paise) FROM credit_log").fetchone()[0]


def test_an_approved_call_is_placed_once_and_saved(db, api, ready, call):
    approve_call(db, call.talk, PHONE)
    sarvam = Sarvam(api)
    result = call(sarvam).run()
    assert (result.status, result.seconds, result.has_words) == ("connected", 61, True)
    body = sarvam.sent[0][2]
    assert body["user_config"]["user_phone_number"] == PHONE
    # Two minutes of the agent, and three half minutes of the line.
    assert cost(db) == 760
    turns = db.execute("SELECT speaker FROM turns ORDER BY rowid").fetchall()
    assert [turn[0] for turn in turns] == ["dubash", "supplier"]
    assert (ready.data_path / "recordings" / f"{call.talk}.wav").exists()
    with pytest.raises(CallRefused, match="already used"):
        call(sarvam).run()
    assert sum(sent[0] == "POST" for sent in sarvam.sent) == 1


def test_the_limit_is_not_in_the_request(db, api, call):
    approve_call(db, call.talk, PHONE)
    sarvam = Sarvam(api)
    call(sarvam).run()
    told = sarvam.sent[0][2]["app_config"]["agent_variables"]
    # These two are random letters, which can hold any digits.
    told = {name: told[name] for name in told if name not in ("tool_token", "conversation_id")}
    assert "700" not in json.dumps(told)


def test_nobody_is_called_without_approval(api, call):
    sarvam = Sarvam(api)
    with pytest.raises(CallRefused, match="not approved"):
        call(sarvam).run()
    assert sarvam.sent == []


@pytest.mark.parametrize("setting", ["real_calls_enabled", "public_demo"])
def test_it_is_locked_by_the_settings(db, api, ready, call, setting):
    approve_call(db, call.talk, PHONE)
    setattr(ready, setting, not getattr(ready, setting))
    sarvam = Sarvam(api)
    with pytest.raises(CallRefused, match="off"):
        call(sarvam).run()
    assert sarvam.sent == []


@pytest.mark.parametrize("hour", [9, 19, 23])
def test_nobody_is_called_early_or_late(db, api, call, hour):
    approve_call(db, call.talk, PHONE)
    sarvam = Sarvam(api)
    with pytest.raises(CallRefused, match="only from"):
        call(sarvam, NOON.replace(hour=hour)).run()
    assert sarvam.sent == []


def test_the_budget_stops_the_call(db, api, ready, call):
    ready.session_budget_rupees = 1
    approve_call(db, call.talk, PHONE)
    sarvam = Sarvam(api)
    with pytest.raises(BudgetReached):
        call(sarvam).run()
    assert sarvam.sent == []


def test_an_unanswered_call_is_free(db, api, call):
    approve_call(db, call.talk, PHONE)
    assert call(Sarvam(api, "no_answer")).run().status == "no_answer"
    assert cost(db) == 0
    assert db.execute("SELECT state FROM conversations").fetchone()[0] == "interrupted"


def test_a_refused_request_is_free_and_an_unclear_one_is_not(db, api, call, new_talk):
    def error(code):
        return urllib.error.HTTPError("https://apps.sarvam.ai", code, "", {}, None)

    approve_call(db, call.talk, PHONE)
    with pytest.raises(NotConnected):
        call(Sarvam(api, refuses=error(400))).run()
    assert cost(db) == 0
    # The approval is used up. The same number is not called a second time by itself.
    with pytest.raises(CallRefused, match="already called"):
        approve_call(db, new_talk("Real Shop again"), PHONE)


def test_it_may_have_called_so_the_cost_stays(db, api, call):
    approve_call(db, call.talk, PHONE)
    with pytest.raises(ConnectionError, match="may have called"):
        call(Sarvam(api, refuses=TimeoutError())).run()
    assert cost(db) > 0


def test_a_refused_recording_leaves_nothing(db, api, ready, call):
    approve_call(db, call.talk, PHONE)
    db.execute("UPDATE conversations SET outcome = 'recording_refused', state = 'finished'")
    sarvam = Sarvam(api)
    assert call(sarvam).run().has_words is False
    assert [sent[0] for sent in sarvam.sent] == ["POST"]
    assert db.execute("SELECT COUNT(*) FROM turns").fetchone()[0] == 0


@pytest.mark.parametrize("phone", ["9829012345", "+1 202 555 0100", "+910829012345", "100"])
def test_only_full_indian_numbers(db, call, phone):
    with pytest.raises(CallRefused):
        approve_call(db, call.talk, phone)


def test_only_sarvam_can_say_how_a_call_ended(db, api, ready, call):
    approve_call(db, call.talk, PHONE)
    body = {"status": "connected", "duration": 5}
    assert api.post(f"/calls/{call.talk}/wrong", json=body).status_code == 401
    # Before the call is placed, even the right address changes nothing.
    api.post(f"/calls/{call.talk}/{call_token(ready, call.talk)}", json=body)
    assert db.execute("SELECT status FROM phone_calls").fetchone()[0] is None


# From the app

SHOP = {
    "name": "Wani Furniture",
    "phone": PHONE,
    "area": "Jawahar Nagar, Jaipur",
    "source": "https://shop.example/contact",
}
CARD = {
    "user_name": "Asha",
    "user_language": "Hindi",
    "item": "plastic chairs",
    "quantity": 50,
    "needed_by": "2027-01-01",
    "max_price_rupees": "700",
}


@pytest.fixture
def app(ready, db, monkeypatch):
    server = create_app(ready)
    server.state.llm = server.state.speech = object()
    monkeypatch.setattr("dubash.conversations.manager.now", lambda: NOON)
    with TestClient(server, "http://localhost") as client:
        client.sarvam = Sarvam(client)

        def real_call(settings, guard, conversation):
            return RealCall(
                settings,
                guard,
                conversation,
                send=client.sarvam,
                sleep=lambda _: None,
                moment=lambda: NOON,
            )

        client.manager = server.state.manager = ConversationManager(
            ready, server.state.guard, object(), object(), real_call=real_call
        )
        yield client


def make(app, **more):
    task = app.post("/api/tasks", json={**CARD, "shops": [SHOP], **more}).json()["id"]
    return task, app.get(f"/api/tasks/{task}").json()


def test_a_real_shop_is_called_from_the_app(app):
    task, shown = make(app)
    assert shown["real"] is True
    [shop] = shown["shops"]
    wrong = app.post(f"/api/shops/{shop['id']}/call", json={"last_four": "0000"})
    assert wrong.status_code == 409 and app.sarvam.sent == []
    assert app.post(f"/api/shops/{shop['id']}/call", json={"last_four": "2345"}).status_code == 200
    app.manager.wait(task)
    shown = app.get(f"/api/tasks/{task}").json()
    assert shown["state"] == "NoGoodOffer" and shown["report"]
    assert [turn["speaker"] for turn in shown["conversations"][0]["turns"]] == [
        "dubash",
        "supplier",
    ]
    again = app.post(f"/api/shops/{shop['id']}/call", json={"last_four": "2345"})
    assert again.status_code == 409 and "already called" in again.json()["detail"]
    assert app.get(f"/api/tasks/{task}").json()["state"] == "NoGoodOffer"


def test_real_shops_never_hear_a_practice_price(app):
    """An AI supplier's offer is invented. Telling it to a real shop would be a lie."""
    _, shown = make(app, suppliers=[{"name": "Sharma Store"}])
    assert shown["real"] is False
    reply = app.post(f"/api/shops/{shown['shops'][0]['id']}/call", json={"last_four": "2345"})
    assert reply.status_code == 409 and "practice" in reply.json()["detail"]
    assert app.sarvam.sent == []


def test_approving_the_plan_calls_no_real_shop(app):
    task, _ = make(app)
    assert app.post(f"/api/tasks/{task}/approve-plan", json={}).status_code == 409
    assert app.get(f"/api/tasks/{task}").json()["state"] == "AwaitingPlanApproval"
    assert app.sarvam.sent == []


def test_a_practice_supplier_and_a_real_shop_with_one_name_stay_apart(db):
    practice = find_or_add(db, "Wani Furniture", "Hindi")
    db.execute("UPDATE contacts SET last_price_paise = 65000")
    real = find_or_add_shop(db, "Wani Furniture", PHONE)
    assert real != practice and find_or_add_shop(db, "Wani", PHONE) == real
    assert find_or_add(db, "Wani Furniture", None) == practice


@pytest.mark.parametrize("wrong", [{"phone": "9829012345"}, {"source": "javascript:alert(1)"}])
def test_a_shop_needs_a_number_and_a_web_page(app, wrong):
    card = {**CARD, "shops": [{**SHOP, **wrong}]}
    assert app.post("/api/tasks", json=card).status_code == 422
