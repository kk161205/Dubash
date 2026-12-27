"""The only place that calls Sarvam 105B."""

import random
import threading
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from typing import Any, Literal

from sarvamai import SarvamAI
from sarvamai.core.api_error import ApiError
from sarvamai.types import ChatCompletionResponseMessage

from .credits import CreditGuard, llm_paise

PLANNING_MODEL = "sarvam-105b"
CONVERSATION_MODEL = "sarvam-105b-conversations"


# Sarvam allows 60 requests a minute for the whole account, and the allowance fills up again
# second by second. A refused request is free, so waiting is safe.
RATE_LIMIT_TRIES = 12
SECONDS_BETWEEN = 1.05
# After a refusal, requests leave one at a time for this long. Long waits would leave talks silent.
QUEUE_SECONDS = 20.0


# A person who typed something must not wait behind the talks for longer than needed.
MOST_PATIENCE_SECONDS = 8.0
# Set in the threads of talks, which can wait. Everything else has a person waiting for it.
_in_a_talk: ContextVar[bool] = ContextVar("in_a_talk", default=False)


@contextmanager
def talking() -> Iterator[None]:
    """Requests in here let the requests of people who are waiting go first."""
    token = _in_a_talk.set(True)
    try:
        yield
    finally:
        _in_a_talk.reset(token)


class RateQueue:
    """Talks that run together share one allowance, so after a refusal they take turns."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._next = 0.0
        self._until = 0.0
        self._people = 0

    @contextmanager
    def person(self) -> Iterator[None]:
        """Somebody was refused and waits. Until then the talks hold back."""
        with self._lock:
            self._people += 1
        try:
            yield
        finally:
            with self._lock:
                self._people -= 1

    def refused(self) -> None:
        with self._lock:
            self._until = time.monotonic() + QUEUE_SECONDS

    def wait(self) -> None:
        """For talks only."""
        start = time.monotonic()
        while self._people and time.monotonic() - start < MOST_PATIENCE_SECONDS:
            time.sleep(0.25)
        with self._lock:
            moment = time.monotonic()
            if moment > self._until:
                return
            turn = max(moment, self._next)
            self._next = turn + SECONDS_BETWEEN + random.uniform(0, 0.1)  # noqa: S311
        if turn > moment:
            time.sleep(turn - moment)


class EmptyAnswer(Exception):
    """The model used its whole output limit on thinking, or returned nothing."""


class SarvamLLM:
    def __init__(self, client: SarvamAI, guard: CreditGuard) -> None:
        self._client = client
        self._guard = guard
        self._queue = RateQueue()

    def answer(self, messages: Sequence[dict[str, Any]], **options: Any) -> str:
        """The model's text. See `chat` for the options."""
        text = self.chat(messages, **options).content
        if not text:
            raise EmptyAnswer("Sarvam 105B returned no text. Raise max_tokens.")
        return text

    def chat(
        self, messages: Sequence[dict[str, Any]], **options: Any
    ) -> ChatCompletionResponseMessage:
        """One answer. If Sarvam is too busy (429), wait and ask again."""
        try:
            return self._try(messages, **options)
        except ApiError as error:
            if error.status_code != 429:
                raise
        self._queue.refused()
        with nullcontext() if _in_a_talk.get() else self._queue.person():
            for tries_left in reversed(range(RATE_LIMIT_TRIES)):
                wait = 1 + (RATE_LIMIT_TRIES - tries_left) / 2 if _in_a_talk.get() else 1
                time.sleep(wait)
                try:
                    return self._try(messages, **options)
                except ApiError as error:
                    if error.status_code != 429 or not tries_left:
                        raise
                self._queue.refused()
        raise AssertionError("not reached")

    def _try(
        self, messages: Sequence[dict[str, Any]], **options: Any
    ) -> ChatCompletionResponseMessage:
        if _in_a_talk.get():
            self._queue.wait()
        return self._chat(messages, **options)

    def _chat(
        self,
        messages: Sequence[dict[str, Any]],
        *,
        model: Literal["sarvam-105b", "sarvam-105b-conversations"] = PLANNING_MODEL,
        max_tokens: int = 1024,
        reasoning_effort: Literal["low", "medium", "high"] | None = "low",
        temperature: float = 0.3,
        response_format: dict[str, Any] | None = None,
        tools: Sequence[dict[str, Any]] | None = None,
        conversation_id: str | None = None,
    ) -> ChatCompletionResponseMessage:
        # One token for each character is more than any real text needs.
        most_tokens_in = sum(len(str(part)) for part in (*messages, *(tools or ())))
        # Sending None turns the thinking off. Leaving it out would keep it on for sarvam-105b.
        options: dict[str, Any] = {}
        if response_format:
            options["response_format"] = response_format
        if tools:
            options["tools"] = tools
        with self._guard.paid_request(
            model,
            llm_paise(most_tokens_in, max_tokens),
            f"up to {most_tokens_in} in, {max_tokens} out",
            conversation_id,
        ) as charge:
            reply = self._client.chat.completions(
                messages=messages,
                model=model,
                max_tokens=max_tokens,
                reasoning_effort=reasoning_effort,
                temperature=temperature,
                **options,
            )
            if reply.usage:
                used_in, used_out = reply.usage.prompt_tokens, reply.usage.completion_tokens
                charge.settle(llm_paise(used_in, used_out), f"{used_in} in, {used_out} out")
        if not reply.choices:
            raise EmptyAnswer("Sarvam 105B returned no answer.")
        return reply.choices[0].message
