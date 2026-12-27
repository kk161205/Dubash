"""The only place that calls Sarvam 105B."""

import random
import threading
import time
from collections.abc import Sequence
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


class RateQueue:
    """Talks that run together share one allowance, so after a refusal they take turns."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._next = 0.0
        self._until = 0.0

    def refused(self) -> None:
        with self._lock:
            self._until = time.monotonic() + QUEUE_SECONDS

    def wait(self) -> None:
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
        for tries_left in reversed(range(RATE_LIMIT_TRIES)):
            self._queue.wait()
            try:
                return self._chat(messages, **options)
            except ApiError as error:
                if error.status_code != 429 or not tries_left:
                    raise
            self._queue.refused()
            time.sleep(1 + (RATE_LIMIT_TRIES - tries_left) / 2)
        raise AssertionError("not reached")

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
