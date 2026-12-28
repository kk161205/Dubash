"""C3: nothing paid is sent once the budget is reached. Sarvam is replaced by a fake."""

import base64
import json
from datetime import UTC, datetime

import httpx
import pytest
from sarvamai import SarvamAI
from sarvamai.core.api_error import ApiError

from dubash.credits import (
    BudgetReached,
    CreditGuard,
    OutOfCredits,
    VoiceDisabled,
    bulbul_paise,
    llm_paise,
    saaras_paise,
    voice_agents_paise,
)
from dubash.llm import SarvamLLM
from dubash.speech import SarvamSpeech


@pytest.fixture
def sent() -> list[httpx.Request]:
    return []


@pytest.fixture
def make_client(sent):
    def make(status: int, answer: dict) -> SarvamAI:
        def handle(request: httpx.Request) -> httpx.Response:
            sent.append(request)
            return httpx.Response(status, json=answer)

        web = httpx.Client(transport=httpx.MockTransport(handle))
        return SarvamAI(api_subscription_key="fake", httpx_client=web)

    return make


@pytest.fixture
def guard(db, settings) -> CreditGuard:
    return CreditGuard(settings.database_path, settings)


def test_prices():
    assert voice_agents_paise(60) == 350
    assert voice_agents_paise(61) == 700
    assert bulbul_paise(1000) == 200
    assert saaras_paise(60) == 49
    assert llm_paise(1_000_000, 0) == 1000
    assert llm_paise(0, 1_000_000) == 2500
    assert bulbul_paise(1) == saaras_paise(1) == llm_paise(1, 1) == 1


def test_request_over_budget_is_not_sent(db, guard, make_client, sent):
    db.execute("INSERT INTO credit_log VALUES ('a', NULL, 'bulbul', '', 1999, 1, '2999-01-01')")
    speech = SarvamSpeech(make_client(200, {}), guard)
    with pytest.raises(BudgetReached):
        speech.speak("Namaste ji", language_code="hi-IN", speaker="aarti_hi_customer")
    assert sent == []


def test_project_budget_holds_across_days(db, guard, make_client, sent):
    db.execute("INSERT INTO credit_log VALUES ('a', NULL, 'bulbul', '', 29999, 1, '2026-01-01')")
    speech = SarvamSpeech(make_client(200, {}), guard)
    with pytest.raises(BudgetReached, match="project"):
        speech.speak("Namaste ji", language_code="hi-IN", speaker="aarti_hi_customer")
    assert sent == []


def test_bulbul_request_and_log(guard, make_client, sent):
    answer = {"request_id": "r", "audios": [base64.b64encode(b"RIFF").decode()]}
    speech = SarvamSpeech(make_client(200, answer), guard)
    sound = speech.speak("x" * 1000, language_code="hi-IN", speaker="aarti_hi_customer")
    body = json.loads(sent[0].content)
    assert sound == b"RIFF"
    assert (body["model"], body["speech_sample_rate"]) == ("bulbul:v4-flash", 16000)
    assert guard.spent_today_paise() == 200


@pytest.mark.parametrize("header", [b"", b"RIFF" + bytes(40)])
def test_bulbul_sound_as_it_is_made(guard, sent, header):
    def handle(request):
        sent.append(request)
        return httpx.Response(200, content=iter([header[:10], header[10:] + b"abc", b"defgh" * 9]))

    web = httpx.Client(transport=httpx.MockTransport(handle))
    speech = SarvamSpeech(SarvamAI(api_subscription_key="fake", httpx_client=web), guard)
    pieces = list(speech.speak_live("x" * 1000, language_code="hi-IN", speaker="aarti_hi_customer"))
    assert b"".join(pieces) == b"abc" + b"defgh" * 9
    assert all(len(piece) % 2 == 0 for piece in pieces)
    body = json.loads(sent[0].content)
    assert (body["model"], body["output_audio_codec"]) == ("bulbul:v4-flash", "linear16")
    assert guard.spent_today_paise() == 200


def test_saaras_request(guard, make_client, sent):
    answer = {"request_id": "r", "transcript": "नमस्ते", "language_code": "hi-IN"}
    heard = SarvamSpeech(make_client(200, answer), guard).listen(b"sound", "task.wav", 4.2)
    assert (heard.text, heard.language_code) == ("नमस्ते", "hi-IN")
    assert b"saaras:v4" in sent[0].read()
    assert guard.spent_today_paise() == saaras_paise(5)


def test_llm_uses_the_real_token_count(guard, make_client, sent):
    answer = {
        "id": "1",
        "created": 1,
        "model": "sarvam-105b",
        "object": "chat.completion",
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": "ठीक है"},
            }
        ],
        "usage": {"prompt_tokens": 100_000, "completion_tokens": 10_000, "total_tokens": 110_000},
    }
    text = SarvamLLM(make_client(200, answer), guard).answer([{"role": "user", "content": "hi"}])
    assert text == "ठीक है"
    assert json.loads(sent[0].content)["model"] == "sarvam-105b"
    assert guard.spent_today_paise() == 125


def test_empty_balance_stops_everything(guard, make_client, sent):
    speech = SarvamSpeech(make_client(402, {"error": {"message": "no credits"}}), guard)
    for _ in range(2):
        with pytest.raises(OutOfCredits):
            speech.speak("Namaste", language_code="hi-IN", speaker="aarti_hi_customer")
    assert len(sent) == 1
    assert guard.spent_today_paise() == 0


def test_rejected_is_free_but_unknown_failures_keep_the_cost(guard):
    with pytest.raises(ApiError), guard.paid_request("bulbul", 100, "test"):
        raise ApiError(status_code=400)
    assert guard.spent_today_paise() == 0
    with pytest.raises(TimeoutError), guard.paid_request("bulbul", 100, "test"):
        raise TimeoutError
    assert guard.spent_today_paise() == 100


def test_voice_is_off_by_default(guard, settings):
    with pytest.raises(VoiceDisabled), guard.paid_request("voice_agents", 350, "1 minute"):
        pytest.fail("The voice conversation started")


def test_budget_starts_again_at_midnight_in_india(db, settings):
    moment = datetime(2026, 12, 25, 18, 29, tzinfo=UTC)
    guard = CreditGuard(settings.database_path, settings, clock=lambda: moment)
    with guard.paid_request("bulbul", 500, "test"):
        pass
    assert guard.spent_today_paise() == 500
    moment = datetime(2026, 12, 25, 18, 30, tzinfo=UTC)
    assert guard.spent_today_paise() == 0


def test_status_pages_never_show_keys(settings, api):
    assert api.get("/api/health").json() == {
        "ok": True,
        "commit": "",
        "sarvam_key_set": False,
        "voice_agent_set": False,
        "live_voice_enabled": False,
        "search_refused": 0,
        "can_search": False,
        "can_call": False,
        "public_demo": False,
    }
    assert api.get("/api/credits").json() == {
        "spent_today_paise": 0,
        "budget_paise": 2000,
        "spent_total_paise": 0,
        "total_budget_paise": 30000,
    }
