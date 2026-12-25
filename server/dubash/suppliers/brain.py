"""Thinks for a dummy supplier with Sarvam 105B. Code fills in and checks every number."""

import json
import logging
import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field, ValidationError

from ..money import format_rupees
from .cards import PriceBook, RoleCard

logger = logging.getLogger(__name__)

LANGUAGE_CODES = {"Hindi": "hi-IN", "English": "en-IN"}
MAX_TURNS = 18
MAX_TRIES = 2
# Supplier turns that use the other language when the plan is `switch_and_return`.
SWITCHED_TURNS = range(3, 6)

PROMPT = """You are playing a person in a spoken conversation. Stay in character.
{persona}
You sell furniture. An assistant called Dubash is calling you about an order.
{directions}

Speak {language} in this reply. Use 25 words or fewer, in natural spoken style.
Answer what Dubash just said.

NUMBERS
{numbers}

Return JSON:
say: your reply.
asked: "lower" if Dubash just asked for a better price, or told you about a cheaper
offer. "price" if it asked your price. Otherwise "other".
rival_rupees: the price of another supplier's offer if Dubash just mentioned one, else null.
goodbye: true only if Dubash has said goodbye, or you are ending the call now."""

WITH_PRICES = """Never write a price yourself, in digits or words. Write {{price}} where it goes.
You can supply {quantity} pieces, delivered by {delivery}. Do not promise anything else.
If Dubash repeats your terms correctly, say yes clearly."""
WITHOUT_PRICES = "Never give a price, a quantity or a delivery date."

PRICE_LINE = {"Hindi": "एक का दाम {price} है।", "English": "It is {price} for one piece."}
# Said when the model gives nothing usable. It has every term, so the talk can move on.
FALLBACK = {
    "Hindi": "एक का दाम {{price}} है। {quantity} पीस {day} तक मिल जाएँगे।",
    "English": "It is {{price}} for one piece. I can send {quantity} pieces by {day}.",
}
NO_PRICE = {"Hindi": "अभी दाम की बात नहीं हो सकती।", "English": "I cannot talk about prices now."}
FINAL = {"Hindi": "यह आख़िरी दाम है।", "English": "That is my final price."}
AMOUNT = r"(?:\d[\d,]{2,}|\bhundred\b|\bthousand\b|(?:सौ|हज़ार|हजार)(?![\u0900-\u097f]))"
PRICE_WORDS = re.compile(AMOUNT, re.IGNORECASE)
# Amounts that are not prices: a number of pieces, or the year in a date.
NOT_PRICES = re.compile(
    AMOUNT + r"\s*(?:pieces?|pcs|chairs?|units?|पीस|कुर्सि)|\b20[2-3]\d\b", re.IGNORECASE
)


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
        self.card = card
        self._llm = llm
        self._conversation_id = conversation_id
        self._history: list[dict[str, str]] = []
        self._vague_price = card.behaviour.vague_price
        self._agreed_before = False
        self._gave_price = False
        self.prices = PriceBook(card.pricing) if card.pricing else None
        self.turns = 0
        self._numbers = WITHOUT_PRICES
        self._fallback = NO_PRICE
        if card.delivery:
            day = card.delivery.date_from(today)
            self._numbers = WITH_PRICES.format(
                quantity=card.delivery.quantity_available,
                delivery=f"{day:%A} {day.day} {day:%B}",
            )
            self._fallback = {
                language: line.format(
                    quantity=card.delivery.quantity_available, day=f"{day.day} {day:%B}"
                )
                for language, line in FALLBACK.items()
            }

    def already_offered(self, paise: int) -> None:
        """For a confirming conversation: the supplier stands by its earlier price."""
        if self.prices:
            self.prices.stand_by(paise)
            self._agreed_before = True

    def language_now(self) -> str:
        start = self.card.languages.start
        if self.card.languages.plan == "switch_and_return" and self.turns + 1 in SWITCHED_TURNS:
            return "English" if start == "Hindi" else "Hindi"
        return start

    def _prompt(self, language: str) -> str:
        behaviour = self.card.behaviour
        directions = [behaviour.scene] if behaviour.scene else []
        if not behaviour.accepts_recording:
            directions.append("You do not agree to be recorded. Say so in your first reply.")
        elif self.prices:
            directions.append("If asked whether you have two minutes, say yes.")
        if self._agreed_before:
            directions.append("You offered {price} earlier, and you still stand by it.")
        if behaviour.asks_budget and not self._agreed_before:
            directions.append("Ask once what the buyer's budget is.")
        if behaviour.pushes_for_yes and not self._agreed_before:
            directions.append("After giving a price, push once for a yes on this call.")
        if language == "Hindi":
            directions.append("Write Hindi in Devanagari.")
        if self.card.languages.plan == "mixed":
            directions.append("Mix common English words into your Hindi, in Latin letters.")
        return PROMPT.format(
            persona=self.card.persona,
            directions="\n".join(directions),
            language=language,
            numbers=self._numbers,
        )

    def reply_to(self, heard: str) -> SupplierReply:
        """`heard` holds only the words that were really played to the supplier."""
        language = self.language_now()
        self._history.append({"role": "user", "content": heard or "(silence)"})
        thought = self._think(language)
        if self.prices and thought.asked == "lower":
            if thought.rival_rupees:
                self.prices.hear_rival(thought.rival_rupees * 100)
            self.prices.asked_for_less()
        say, price = self._fill_price(thought, language)
        self.turns += 1
        # The model sees {price}, not the number, so that it does not copy an old price.
        self._history.append({"role": "assistant", "content": thought.say})
        return SupplierReply(say, language, price, thought.goodbye or self.turns >= MAX_TURNS)

    def cut_in(self, heard: str, line: str) -> None:
        """Remember a planned interruption, so the next reply follows from it."""
        self._history += [
            {"role": "user", "content": heard or "(silence)"},
            {"role": "assistant", "content": line},
        ]

    def _think(self, language: str) -> Thought:
        for _ in range(MAX_TRIES):
            answer = self._llm.answer(
                [{"role": "system", "content": self._prompt(language)}, *self._history],
                model="sarvam-105b-conversations",
                max_tokens=600,
                reasoning_effort=None,
                temperature=0.6,
                response_format=SCHEMA,
                conversation_id=self._conversation_id,
            )
            try:
                thought = Thought.model_validate(json.loads(answer))
            except (json.JSONDecodeError, ValidationError):
                logger.warning("The practice supplier's answer was not readable: %s", answer)
                continue
            if self._made_up_price(thought.say):
                logger.warning("The practice supplier made up a price: %s", thought.say)
                continue
            return thought
        return Thought(say=self._fallback[language], asked="other")

    def _made_up_price(self, say: str) -> bool:
        if self.prices is None and "{price}" in say:
            return True
        return bool(PRICE_WORDS.search(NOT_PRICES.sub("", say)))

    def _fill_price(self, thought: Thought, language: str) -> tuple[str, int | None]:
        say = thought.say
        if self.prices is None:
            return say, None
        first_price = thought.asked == "price" and not self._gave_price
        if "{price}" not in say and (first_price or thought.asked == "lower"):
            say = f"{say} {PRICE_LINE[language]}"
        if "{price}" not in say:
            return say, None
        if self._vague_price:
            say, self._vague_price = self._vague_price, None
            return say, None
        self._gave_price = True
        if thought.asked == "lower" and self.prices.is_final:
            say = f"{say} {FINAL[language]}"
        price = self.prices.current
        return say.replace("{price}", f"₹{format_rupees(price)}"), price
