import json
from types import SimpleNamespace

import httpx
import pytest
from sarvamai import SarvamAI
from sarvamai.core.api_error import ApiError
from sarvamai.types import CreateChatCompletionResponse

from dubash.config import Settings
from dubash.credits import CreditGuard
from dubash.db import create_tables
from dubash.llm import RateQueue, SarvamLLM

ANSWER = {
    "id": "1",
    "object": "chat.completion",
    "created": 1,
    "model": "sarvam-105b",
    "choices": [
        {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Yes"}}
    ],
    "usage": {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6},
}


@pytest.mark.parametrize("effort", [None, "low"])
def test_thinking_is_sent_the_way_sarvam_accepts_it(settings: Settings, effort: str | None) -> None:
    create_tables(settings.database_path)
    sent = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json=ANSWER)

    client = SarvamAI(
        api_subscription_key="test",
        httpx_client=httpx.Client(transport=httpx.MockTransport(answer)),
    )
    llm = SarvamLLM(client, CreditGuard(settings.database_path, settings))
    llm.answer([{"role": "user", "content": "Hello"}], reasoning_effort=effort)
    # Sarvam refuses the word "none". Only null turns the thinking off.
    assert "reasoning_effort" in sent[0]
    assert sent[0]["reasoning_effort"] == effort


def test_a_busy_sarvam_is_asked_again(settings: Settings, monkeypatch) -> None:
    create_tables(settings.database_path)
    waits, calls = [], []
    monkeypatch.setattr("dubash.llm.time.sleep", waits.append)

    def completions(**_):
        calls.append(1)
        if len(calls) < 3:
            raise ApiError(status_code=429)
        return CreateChatCompletionResponse.model_validate(ANSWER)

    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    guard = CreditGuard(settings.database_path, settings)
    assert SarvamLLM(client, guard).answer([{"role": "user", "content": "Hello"}]) == "Yes"
    assert len(waits) >= 2 and max(waits) < 5


def test_talks_let_a_waiting_person_go_first(monkeypatch):
    slept = []
    queue = RateQueue()
    clock = iter(range(0, 1000, 3))
    monkeypatch.setattr("dubash.llm.time.sleep", slept.append)
    monkeypatch.setattr("dubash.llm.time.monotonic", lambda: next(clock))
    with queue.person():
        queue.wait()
    assert slept  # It held back, but not for ever.
    slept.clear()
    queue.wait()
    assert not slept
