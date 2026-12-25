"""Thinks for a dummy supplier with Sarvam 105B. Code fills in and checks every number."""

import json
import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field, ValidationError

from ..money import format_rupees
from .cards import PriceBook, RoleCard

LANGUAGE_CODES = {"Hindi": "hi-IN", "English": "en-IN"}
MAX_TURNS = 24
# Supplier turns that use the other language when the plan is `switch_and_return`.
SWITCHED_TURNS = range(3, 6)

PROMPT = """You are playing a person in a spoken conversation. Stay in character.
{persona}
You sell furniture. An assistant called Dubash is calling you about an order.

Speak {language} in this reply. Use 25 words or fewer, in natural spoken style.
{script}
Answer what Dubash just said. If asked whether you have two minutes, say yes.
If Dubash repeats your terms correctly, say yes clearly.

NUMBERS
Never write a price yourself, in digits or words. Write {{price}} where the price goes.
You can supply {quantity} pieces, delivered by {delivery}. Do not promise anything else.

Return JSON:
say: your reply.
asked: "lower" if Dubash just asked for a better price, or told you about a cheaper
offer. "price" if it asked your price. Otherwise "other".
rival_rupees: the price of another supplier's offer if Dubash just mentioned one, else null.
goodbye: true only if Dubash has said goodbye or ended the conversation."""

FALLBACK = {"Hindi": "जी, एक का दाम {price} है।", "English": "It is {price} for one piece."}
FINAL = {"Hindi": "यह आख़िरी दाम है।", "English": "That is my final price."}
PRICE_WORDS = re.compile(r"\d{3,}|\bhundred\b|\bthousand\b|सौ|हज़ार|हजार", re.IGNORECASE)


class Thought(BaseModel):
    say: str = Field(min_length=1, max_length=400)
    asked: Literal["lower", "price", "other"]
    rival_rupees: int | None = None
    goodbye: bool = False


SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "name": "supplier_reply",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "say": {"type": "string"},
                "asked": {"type": "string", "enum": ["lower", "price", "other"]},
                "rival_rupees": {"type": ["integer", "null"]},
                "goodbye": {"type": "boolean"},
            },
            "required": ["say", "asked", "rival_rupees", "goodbye"],
            "additionalProperties": False,
        },
    },
}


class Thinker(Protocol):
    def answer(self, messages: list[dict[str, Any]], **options: Any) -> str: ...


@dataclass(frozen=True)
class SupplierReply:
    say: str
    language: str
    price_paise: int | None
    goodbye: bool

    @property
    def language_code(self) -> str:
        return LANGUAGE_CODES[self.language]


class SupplierBrain:
    def __init__(
        self, card: RoleCard, llm: Thinker, today: date, conversation_id: str | None = None
    ) -> None:
        if card.pricing is None or card.delivery is None:
            raise ValueError("This supplier has no prices, so it needs its own behaviour.")
        self._card = card
        self._llm = llm
        self._conversation_id = conversation_id
        self._delivery = card.delivery.date_from(today)
        self._history: list[dict[str, str]] = []
        self.prices = PriceBook(card.pricing)
        self.turns = 0

    def language_now(self) -> str:
        start = self._card.languages.start
        if self._card.languages.plan == "switch_and_return" and self.turns + 1 in SWITCHED_TURNS:
            return "English" if start == "Hindi" else "Hindi"
        return start

    def _prompt(self, language: str) -> str:
        return PROMPT.format(
            persona=self._card.persona,
            language=language,
            script="Write Hindi in Devanagari." if language == "Hindi" else "",
            quantity=self._card.delivery.quantity_available,
            delivery=f"{self._delivery:%A} {self._delivery.day} {self._delivery:%B %Y}",
        )

    def reply_to(self, heard: str) -> SupplierReply:
        """`heard` holds only the words that were really played to the supplier."""
        language = self.language_now()
        self._history.append({"role": "user", "content": heard or "(silence)"})
        answer = self._llm.answer(
            [{"role": "system", "content": self._prompt(language)}, *self._history],
            model="sarvam-105b-conversations",
            max_tokens=600,
            reasoning_effort="none",
            temperature=0.6,
            response_format=SCHEMA,
            conversation_id=self._conversation_id,
        )
        thought = self._read(answer, language)
        if thought.asked == "lower":
            if thought.rival_rupees:
                self.prices.hear_rival(thought.rival_rupees * 100)
            self.prices.asked_for_less()
        say, price = self._fill_price(thought, language)
        self.turns += 1
        self._history.append({"role": "assistant", "content": say})
        return SupplierReply(say, language, price, thought.goodbye or self.turns >= MAX_TURNS)

    @staticmethod
    def _read(answer: str, language: str) -> Thought:
        """A broken answer becomes a plain price, so the conversation can go on."""
        try:
            return Thought.model_validate(json.loads(answer))
        except (json.JSONDecodeError, ValidationError):
            return Thought(say=FALLBACK[language], asked="price")

    def _fill_price(self, thought: Thought, language: str) -> tuple[str, int | None]:
        say = thought.say
        needs_price = thought.asked != "other"
        if PRICE_WORDS.search(say) or (needs_price and "{price}" not in say):
            say = FALLBACK[language]
        if "{price}" not in say:
            return say, None
        if thought.asked == "lower" and self.prices.is_final:
            say = f"{say} {FINAL[language]}"
        price = self.prices.current
        return say.replace("{price}", f"₹{format_rupees(price)}"), price
