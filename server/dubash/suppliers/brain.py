"""Thinks for a dummy supplier with Sarvam 105B. Code fills in and checks every number."""

import json
import logging
import re
from copy import copy
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol

from pydantic import BaseModel, Field, ValidationError

from ..conversations.store import language_of
from ..desk.offers import CLAUSES, SAID_NO
from ..desk.units import ANY
from ..money import format_rupees
from ..numbers import with_digits
from .cards import Delivery, PriceBook, RoleCard

logger = logging.getLogger(__name__)

LANGUAGE_CODES = {"Hindi": "hi-IN", "English": "en-IN"}
MAX_TURNS = 18
MAX_TRIES = 2
# Supplier turns that use the other language when the plan is `switch_and_return`.
SWITCHED_TURNS = range(3, 6)

PROMPT = """You are playing a person in a spoken conversation. Stay in character.
{persona}
{work} Unless you are told otherwise here,
talk only about what Dubash is calling for.
{directions}

Speak {language} in this reply, the way people talk in a shop. One or two short sentences,
usually under 15 words and never more than 25. Never sound like a customer service agent, and
do not repeat Dubash's words or offer help. Answer what Dubash just said.

NUMBERS
{numbers}

Return JSON:
say: your reply.
goodbye: true only if Dubash has said goodbye, or you are ending the call now."""

WITH_PRICES = """Never write a price yourself, in digits or words. Write {{price}} where it goes.
If Dubash names a price, do not repeat its number.
{{price}} is always for one piece, never for the whole order.
You can supply any order of up to {quantity} pieces, delivered by {delivery}. If
Dubash asks for a later day, you are early enough, so say yes and name your own day. Do not
promise anything else. If Dubash repeats the order with the right price and date, begin with a clear
yes. An order for fewer pieces is fine, so never correct the number."""
REPAIR_PRICES = """Never write a price yourself, in digits or words. Write {{price}} where it goes.
If Dubash names a price, do not repeat its number.
{{price}} is always for the whole job, with your visit and the usual parts. You can come on
{delivery}. If Dubash asks for a later day, you are early enough, so say yes and name your own
day. Do not promise anything else. You do this kind of work, whatever is broken. If
Dubash repeats the job with the right price and day, begin with a clear yes."""
WORK = {
    "goods": "You sell the kind of thing that Dubash asks for, and it is calling about an order.",
    "repair": "You repair things in people's homes, and Dubash is calling about a job.",
}
WITHOUT_PRICES = "Never give a price, a quantity or a delivery date."

# What the supplier does about its price in this reply. Code decides it before the model speaks.
FIRST_PRICE = (
    "Dubash does not know your price yet. If it asks, say {price} at once. Never refuse to"
    " give it, and never say that you will tell it later."
)
# Without the number, the supplier cannot tell that Dubash repeated it correctly.
EXACTLY = """
That is NUMBER rupees now. If Dubash says NUMBER, the price is right. Write {price} for it."""
COMES_DOWN = (
    """Dubash asked for a better price. After a little hesitation, you come down to {price}.
Sound reluctant, in your own words, and give a short reason, such as wanting the work.
Do not agree to any other price."""
    + EXACTLY
)
REFUSES = (
    """Dubash asked for a better price. Say no this time. Give one short reason of a real shop
owner, such as your costs or your small profit, and stay at {price}. Do not say
that it is your last price."""
    + EXACTLY
)
STAYS = """Dubash asked for a better price. You cannot go below {price}. Say that.""" + EXACTLY
WRONG_PRICE = """Dubash repeated a wrong price. Do not say yes. Say kindly that it is {price}."""
UNHEARD_PRICE = (
    """Dubash spoke over you and did not hear your price. Say again that it is {price}, and
do not agree to any other price."""
    + EXACTLY
)
SAME_PRICE = """Your price is still {price}. Say it only if Dubash asks.""" + EXACTLY

CORRECTS = """You looked at the wrong rate before. Say sorry, and that the right price is {price}.
You cannot go below it."""
BACK = "You asked Dubash to wait and you are back now. Answer what it asked before that."

PRICE_LINE = {
    "goods": {"Hindi": "एक का दाम {price} है।", "English": "It is {price} for one piece."},
    "repair": {"Hindi": "पूरे काम के {price} लगेंगे।", "English": "It is {price} for the whole job."},
}
# Said when the model gives nothing usable. It has every term, so the talk can move on.
FALLBACK = {
    "goods": {
        "Hindi": "एक का दाम {{price}} है। {quantity} पीस {day} तक मिल जाएँगे।",
        "English": "It is {{price}} for one piece. I can send {quantity} pieces by {day}.",
    },
    "repair": {
        "Hindi": "पूरे काम के {{price}} लगेंगे। मैं {day} को आ जाऊँगा।",
        "English": "It is {{price}} for the whole job. I can come on {day}.",
    },
}
NO_PRICE = {"Hindi": "अभी दाम की बात नहीं हो सकती।", "English": "I cannot talk about prices now."}
FINAL = {"Hindi": "यह आख़िरी दाम है।", "English": "That is my final price."}
SAYS_FINAL = re.compile(r"\b(?:final|last|lowest)\b|आख़िरी|आखिरी|अंतिम|फाइनल", re.IGNORECASE)
AMOUNT = r"(?:\d[\d,]{2,}|\bhundred\b|\bthousand\b|(?:सौ|हज़ार|हजार)(?![\u0900-\u097f]))"
PRICE_WORDS = re.compile(AMOUNT, re.IGNORECASE)
# Amounts that are not prices: a number of pieces, or the year in a date.
RIVAL = re.compile(r"(?<![\d,])\d[\d,]{2,}")
SMALL_PRICE = re.compile(
    r"(?:(?<=₹)|(?<![\d,.]))\d{1,2}(?:\.\d+)?(?=\s*(?:rupees?|रुपये|रुपए|रुपया)|(?<=₹\d)|(?<=₹\d\d))",
    re.IGNORECASE,
)
NOT_PRICES = re.compile(
    AMOUNT + r"\s*(?:pieces?|pcs|chairs?|units?|kg|kilo|lit(?:re|er)|met(?:re|er)|feet|quintal"
    r"|पीस|कुर्सि|किलो|लीटर|मीटर)|\b20[2-3]\d\b",
    re.IGNORECASE,
)

# What Dubash just did, read from its words.
ASKS_LESS = re.compile(
    r"\b(?:better|lower|less|reduce|discount|cheaper|kam|behtar|chhoot|zyada|mehnga)\b"
    r"|\b(?:too high|a bit high|more than (?:i|we)|(?:last|lowest|final|best) price)\b"
    r"|महंग|महँग|(?:ज़्यादा|ज्यादा) (?:है|लग|हो)|(?:आख़िरी|आखिरी|अंतिम|(?<!प्)लास्ट|last|final)"
    r" (?:दाम|भाव|रेट|कीमत|क़ीमत|price|rate)"
    r"|(?<!से )कम(?! से कम)(?![\u0900-\u097f])|बेहतर|छूट|रियायत|घटा",
    re.IGNORECASE,
)
ASKS_LAST = re.compile(
    r"\b(?:last|lowest|final) (?:price|rate|bhaa?v|daam)\b|(?:आख़िरी|आखिरी|अंतिम|(?<!प्)लास्ट)"
    r" (?:दाम|भाव|रेट|कीमत|क़ीमत|प्राइस)",
    re.IGNORECASE,
)
NOT_ABOUT_PRICE = re.compile(r"better time|बेहतर समय|behtar samay", re.IGNORECASE)
REPEATS_BACK = re.compile(
    r"\b(?:correct|is (?:that|this|it) right|sahi hai|theek hai)\b|सही है|ठीक है", re.IGNORECASE
)
# Stronger than REPEATS_BACK, because "is 650 all right?" is still bargaining.
CHECKS_TERMS = re.compile(
    r"\b(?:is (?:that|this|it) (?:right|correct)|did i (?:hear|get)|just to confirm|repeat|"
    r"yeh sahi hai|sahi hai na)\b|(?:यह|ये|सब) (?:सब )?सही है|सही है ना|दोहरा|रिपीट",
    re.IGNORECASE,
)
ASKS_PRICE = re.compile(
    r"\b(?:price|rate|cost|how much|daam|dam|bhaa?v|kitn\w*)\b|दाम|भाव|कीमत|क़ीमत|रेट|कितने",
    re.IGNORECASE,
)
OTHER_OFFER = re.compile(
    r"\b(?:another|other|offer|doosr\w*|dusr\w*)\b|दूसर|ऑफ़र|ऑफर|और जगह", re.IGNORECASE
)


def without_refused(say: str, heard: str) -> str:
    """Leave out Dubash's own price where the supplier turns it down: "650 is not possible"."""
    theirs = set(RIVAL.findall(heard))
    kept = []
    for clause in CLAUSES.findall(say):
        if SAID_NO.search(clause):
            clause = RIVAL.sub(lambda found: "" if found[0] in theirs else found[0], clause)
        kept.append(clause)
    return "".join(kept)


class Thought(BaseModel):
    say: str = Field(min_length=1, max_length=400)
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
                "goodbye": {"type": "boolean"},
            },
            "required": ["say", "goodbye"],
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
    # The supplier puts the phone down for this long before it goes on.
    away_seconds: int = 0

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
        self._offered_before = False
        self._gave_price = False
        # Dubash spoke over the last price, so it still has to be said.
        self._owes_price = False
        # What Dubash said just before the supplier went away for a moment.
        self._unanswered: str | None = None
        self._correction = card.behaviour.corrects_to
        self._before: tuple[Any, ...] | None = None
        self.prices = PriceBook(card.pricing) if card.pricing else None
        self.turns = 0
        self._numbers = WITHOUT_PRICES
        self._fallback = NO_PRICE
        if card.delivery:
            self._promise(card.delivery, card.delivery.date_from(today))

    def _by_unit(self, words: str) -> str:
        """The price is for one kilo of rice, and not for one piece."""
        unit = ANY.get(self.card.sold_by)
        if not unit:
            return words
        words = words.replace("one piece", f"one {unit.one}").replace("pieces", unit.many)
        return words.replace("एक का", f"एक {unit.hindi} का").replace("पीस", unit.hindi)

    def _promise(self, delivery: Delivery, day: date) -> None:
        prices = REPAIR_PRICES if self.card.work == "repair" else self._by_unit(WITH_PRICES)
        self._numbers = prices.format(
            quantity=delivery.quantity_available, delivery=f"{day:%A} {day.day} {day:%B}"
        )
        self._numbers += (
            "\nSay these only when Dubash asks about them, as your own words to it: " + "{terms}"
        )
        self._fallback = {
            language: self._by_unit(line).format(
                quantity=delivery.quantity_available, day=f"{day.day} {day:%B}"
            )
            for language, line in FALLBACK[self.card.work].items()
        }

    def already_offered(self, paise: int, day: date) -> None:
        """For a confirming conversation: the supplier stands by its earlier price and day."""
        if self.prices:
            self.prices.stand_by(paise)
            self._agreed_before = True
        if self.card.delivery:
            self._promise(self.card.delivery, day)

    def called_again(self, paise: int, day: date) -> None:
        """The same buyer calls a second time. The offer stands, and less may still be possible."""
        if self.prices:
            self.prices.go_on_from(paise)
            self._gave_price = self._offered_before = True
        if self.card.delivery:
            self._promise(self.card.delivery, day)

    def language_now(self) -> str:
        start = self.card.languages.start
        if self.card.languages.plan == "switch_and_return" and self.turns + 1 in SWITCHED_TURNS:
            return "English" if start == "Hindi" else "Hindi"
        return start

    def _prompt(self, language: str, about_price: str) -> str:
        behaviour = self.card.behaviour
        directions = [behaviour.scene] if behaviour.scene else []
        if not behaviour.accepts_recording:
            directions.append("You do not agree to be recorded. Say so in your first reply.")
        elif self.prices:
            directions.append("If asked whether you have two minutes, say yes.")
        if self._agreed_before:
            directions.append(
                "You offered {price} earlier, and you still stand by it. When Dubash repeats the"
                " order and it is right, say only a clear yes, in one short sentence."
            )
        elif self.prices:
            if self._offered_before:
                directions.append("You gave Dubash an offer earlier today, and it calls again.")
            directions.append(about_price)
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
            work=WORK[self.card.work],
            directions="\n".join(directions),
            language=language,
            numbers=self._numbers.replace(
                "{terms}",
                self.card.includes.in_hindi(self.card.work)
                if language == "Hindi"
                else self.card.includes.in_words(self.card.work),
            ),
        )

    def reply_to(self, heard: str) -> SupplierReply:
        """`heard` holds only the words that were really played to the supplier."""
        self._before = (
            len(self._history),
            copy(self.prices),
            self._gave_price,
            self._vague_price,
            self._owes_price,
            self.turns,
            self._unanswered,
            self._correction,
        )
        language = self.language_now()
        away = self.card.behaviour.away
        if away and self.turns + 1 == away.reply:
            self._unanswered = heard
            self.turns += 1
            self._history += [
                {"role": "user", "content": heard or "(silence)"},
                {"role": "assistant", "content": away.say},
            ]
            return SupplierReply(away.say, language, None, False, away.seconds)
        self._history.append({"role": "user", "content": heard or "(silence)"})
        back = self._unanswered is not None
        if back:
            heard, self._unanswered = f"{self._unanswered} {heard}", None
        corrects = self._corrects(heard)
        owed, wrong = self._owes_price, corrects or self._repeats_wrongly(heard)
        asked_less = None if owed or wrong else self._bargain(heard)
        about_price = FIRST_PRICE
        if owed:
            about_price = UNHEARD_PRICE
        elif wrong:
            about_price = CORRECTS if corrects else WRONG_PRICE
        elif self._gave_price:
            about_price = {None: SAME_PRICE, True: COMES_DOWN, False: STAYS}[asked_less]
            if asked_less is False and not self.prices.is_final:
                about_price = REFUSES
        if self.prices:
            about_price = about_price.replace("NUMBER", format_rupees(self.prices.current))
        if back:
            about_price = f"{BACK}\n{about_price}"
        thought = self._think(language, about_price)
        must_say = (
            owed
            or wrong
            or asked_less is not None
            or (not self._gave_price and bool(ASKS_PRICE.search(heard)))
        )
        bargained = corrects or asked_less is not None or (owed and self.prices.is_final)
        say, price = self._fill_price(thought.say, language, must_say, bargained)
        self._owes_price = False
        asks = self.card.behaviour.asks
        if 1 <= self.turns <= len(asks) and not thought.goodbye:
            say = f"{say} {asks[self.turns - 1]}"
        self.turns += 1
        # The model sees {price}, not the number, so that it does not copy an old price.
        self._history.append({"role": "assistant", "content": thought.say})
        # A busy supplier still answers "when can I call?". The model sometimes hangs up first.
        asked = self.prices is None and heard.rstrip().endswith("?")
        leaves = thought.goodbye and not asked
        return SupplierReply(say, language, price, leaves or self.turns >= MAX_TURNS)

    def take_back(self) -> None:
        """Forget the last reply. Dubash went on speaking, so it was never said."""
        if self._before is None:
            return
        length, prices, gave, vague, owes, turns, unanswered, correction = self._before
        del self._history[length:]
        self.prices, self._gave_price, self._vague_price = prices, gave, vague
        self._owes_price, self.turns, self._before = owes, turns, None
        self._unanswered, self._correction = unanswered, correction

    def was_cut(self, reply: SupplierReply, heard: str) -> None:
        """Dubash spoke over the last reply and heard only this much of it."""
        if self._history and self._history[-1]["role"] == "assistant":
            shown = self._own_numbers(heard) if heard else ""
            self._history[-1]["content"] = f"{shown}... (Dubash spoke over the rest)"
        if reply.price_paise is not None and f"₹{format_rupees(reply.price_paise)}" not in heard:
            self._owes_price = True

    def _amounts(self, heard: str) -> list[int]:
        # A price below 100 counts too, if it is said as one: "another shop offers 28 rupees".
        words = NOT_PRICES.sub("", with_digits(heard))
        numbers = {*RIVAL.findall(words), *SMALL_PRICE.findall(words)}
        return [round(float(number.replace(",", "")) * 100) for number in numbers]

    def _corrects(self, heard: str) -> bool:
        """The supplier notices its own mistake when it hears the price again."""
        if not (self._correction and self.prices and CHECKS_TERMS.search(heard)):
            return False
        if self.prices.current not in self._amounts(heard):
            return False
        self.prices.stand_by(self._correction)
        self._correction = None
        return True

    def _repeats_wrongly(self, heard: str) -> bool:
        """ "So 650 rupees, is that right?", when the price is 680."""
        if self.prices is None or not self._gave_price or OTHER_OFFER.search(heard):
            return False
        amounts = self._amounts(heard)
        return bool(CHECKS_TERMS.search(heard) and amounts and self.prices.current not in amounts)

    def _bargain(self, heard: str) -> bool | None:
        """None if Dubash did not bargain. Otherwise, whether the price came down."""
        if self.prices is None or not self._gave_price:
            return None
        before = self.prices.current
        rivals = [paise for paise in self._amounts(heard) if paise < before]
        told_rival = bool(rivals and OTHER_OFFER.search(heard))
        if not rivals and REPEATS_BACK.search(heard):
            return None
        if not rivals and not ASKS_LESS.search(NOT_ABOUT_PRICE.sub("", heard)):
            return None
        if told_rival:
            self.prices.hear_rival(min(rivals))
        return self.prices.asked_for_less(bool(ASKS_LAST.search(heard))) < before

    def cut_in(self, heard: str, line: str) -> None:
        """Remember a planned interruption, so the next reply follows from it."""
        self._history += [
            {"role": "user", "content": heard or "(silence)"},
            {"role": "assistant", "content": line},
        ]

    def _think(self, language: str, about_price: str) -> Thought:
        messages = [{"role": "system", "content": self._prompt(language, about_price)}]
        messages += self._history
        # The last words count most, and the history may be in the other language.
        messages[-1] = {
            "role": "user",
            "content": f"{messages[-1]['content']}\n(Answer in {language}.)",
        }
        wrong_language = None
        correction = ""
        for _ in range(MAX_TRIES):
            last = {**messages[-1], "content": messages[-1]["content"] + correction}
            answer = self._llm.answer(
                [*messages[:-1], last],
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
            thought.say = self._own_numbers(thought.say)
            if self.prices and not self.prices.is_final and SAYS_FINAL.search(thought.say):
                # Only the price book decides which price is the last one.
                wrong_language = thought
                correction = "\n(Do not call it your last or final price or word.)"
                continue
            if self._made_up_price(without_refused(thought.say, messages[-1]["content"])):
                logger.warning("The practice supplier made up a price: %s", thought.say)
                correction = "\n(Write no amount of money, not even theirs. Only {price}.)"
                continue
            if self._speaks(thought.say, language):
                return thought
            logger.warning("The practice supplier did not speak %s: %s", language, thought.say)
            wrong_language = thought
            correction = f'\n(You wrote "{thought.say}". Say the same thing only in {language}.)'
        return wrong_language or Thought(say=self._fallback[language])

    def _speaks(self, say: str, language: str) -> bool:
        words = say.replace("{price}", "")
        if self.card.languages.plan == "mixed" or not any(map(str.isalpha, words)):
            return True
        if language == "Hindi":
            # Shop Hindi is full of English words, so one word in three is enough.
            hindi = len(re.findall(r"[\u0900-\u0963]+", words))
            return hindi * 3 >= hindi + len(re.findall(r"[A-Za-z]+", words))
        return language_of(words) == language

    def _made_up_price(self, say: str) -> bool:
        if self.prices is None and "{price}" in say:
            return True
        if self.card.delivery:
            say = re.sub(rf"(?<![₹\d]){self.card.delivery.quantity_available}(?!\d)", "", say)
        return bool(PRICE_WORDS.search(NOT_PRICES.sub("", say)))

    def _own_numbers(self, say: str) -> str:
        """The supplier's real price, written as a number, is not made up."""
        if self.prices is None:
            return say
        now = format_rupees(self.prices.current)
        mine = rf"₹?\s?(?<!\d){now}(?!\d)(?:\s*(?:rupees|रुपये|रुपए))?"
        return " ".join(re.sub(mine, " {price}", say).split())

    def _fill_price(
        self, say: str, language: str, must_say: bool, bargained: bool
    ) -> tuple[str, int | None]:
        if self.prices is None:
            return say, None
        if must_say and "{price}" not in say:
            say = f"{say} {self._by_unit(PRICE_LINE[self.card.work][language])}"
        if "{price}" not in say:
            return say, None
        if self._vague_price:
            say, self._vague_price = self._vague_price, None
            return say, None
        self._gave_price = True
        if bargained and self.prices.is_final and not SAYS_FINAL.search(say):
            say = f"{say} {FINAL[language]}"
        price = self.prices.current
        say = re.sub(r"₹\s*(?=\{price\})", "", say)  # The model writes the sign too.
        return say.replace("{price}", f"₹{format_rupees(price)}"), price
