"""The only place that calls Sarvam 105B."""

import time
from collections.abc import Sequence
from typing import Any, Literal

from sarvamai import SarvamAI
from sarvamai.core.api_error import ApiError
from sarvamai.types import ChatCompletionResponseMessage

from .credits import CreditGuard, llm_paise

PLANNING_MODEL = "sarvam-105b"
CONVERSATION_MODEL = "sarvam-105b-conversations"


# Sarvam limits requests by the minute. A refused request is free, so waiting is safe.
RATE_LIMIT_WAITS = (2, 5, 15, 30)


class EmptyAnswer(Exception):
    """The model used its whole output limit on thinking, or returned nothing."""


class SarvamLLM:
    def __init__(self, client: SarvamAI, guard: CreditGuard) -> None:
        self._client = client
        self._guard = guard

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
        for wait in RATE_LIMIT_WAITS:
            try:
                return self._chat(messages, **options)
            except ApiError as error:
                if error.status_code != 429:
                    raise
            time.sleep(wait)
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
