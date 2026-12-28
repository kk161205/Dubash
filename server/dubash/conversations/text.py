"""A cheap conversation in text. Sarvam 105B plays Dubash with its real prompt and tools.

It checks manners, bargaining and safety. It does not prove that the voice version works.
"""

import json
import re
import threading
from types import SimpleNamespace
from typing import Any, Protocol

from fastapi import HTTPException
from pydantic import ValidationError

from ..api.tools import run_tool
from ..config import PROGRAM, Settings
from ..db import connect, new_id
from ..desk.brief import NOBODY, AgentBrief, ConfirmBrief, build_brief, build_confirm_brief
from ..desk.confirming import agrees_to_all, answer_to_read_out, load_approved
from ..desk.offers import agrees, second_opening
from ..desk.rules import Move
from ..desk.terms import TOPICS, Terms, load_terms
from ..llm import talking
from ..numbers import with_digits
from ..suppliers.brain import SupplierBrain
from .guards import (
    HUMAN_CLAIM,
    ORDERS,
    PROMISES_ITSELF,
    WANTS_PERSON,
    asks_for_less,
    calls_it_fine,
    ends_the_call,
    says_confirmed,
    says_it_is_an_ai,
    without_made_up_terms,
)
from .small_talk import only_what_is_true
from .store import Turn, language_in_talk, language_of, outcome_of, save_conversation

AGENT = PROGRAM / "agent"
# How much of the greeting a supplier hears when it cuts in at once.
OPENING_WORDS = 3
MAX_TOOL_ROUNDS = 5
# Average speaking speed, used to give the turns believable times.
MS_PER_CHARACTER = 70
MOST_CORRECTIONS = 2
# The desk's last moves, and how the talk ends.
GOODBYES = {"HOLD": "offer", "DECLINE": "no_offer"}
WRONG_NUMBER = (
    "(Nobody heard that. Nobody has said {numbers}. Say it again in the same language, with the"
    " right number.)"
)


ACTS_HUMAN = (
    "(Nobody heard that. You are an AI, not a person or a buyer. Answer what they"
    " really asked, in the same language. Only if they asked about you, say kindly that you are an"
    " AI. If they asked how serious the buyer is, say that they will decide after comparing.)"
)
ORDERS_NOTHING = (
    "(Nobody heard that. Nothing is being ordered. You are only asking for the price. Say it again"
    " in the same language, without saying that you order.)"
)
AGREES_NOTHING = (
    "(Nobody heard that. You called a price fine or agreed to something. Only the buyer decides."
    " Say it again in the same language, without any opinion on the price.)"
)


CANNOT_COME = (
    "(Nobody heard that. You are an AI, so you cannot come, pay or fetch anything. Say it again in"
    " the same language: you will pass it on to your customer.)"
)
PERSON_WANTED = {
    "Hindi": "जी, मैं AI असिस्टेंट हूँ। मैं {buyer} को बता दूँगी कि आप सीधे उनसे बात करना चाहते हैं। धन्यवाद, नमस्ते।",
    "English": "I understand. I am an AI assistant, so I will tell {buyer} that you want to speak"
    " to them directly. Thank you, goodbye.",
}
NOT_CONFIRMED_YET = (
    "(Nobody heard that. Nothing is confirmed yet, because the shop has not agreed to the whole"
    " order. Call confirm_terms, or say it again without that.)"
)


def big_numbers(text: str) -> set[str]:
    """Numbers of 100 or more, without commas. Prices are among them."""
    plain = re.sub(r"(?<=\d),(?=\d)", "", with_digits(text))
    return {number for number in re.findall(r"\d+", plain) if int(number) >= 100}


REACTION = (
    "What you say next, before the question that follows by itself. In the language that they just"
    " spoke, 3 to 14 words. If they asked something, answer it here. Your customer decides"
    " after comparing the offers, and you know nothing else about them. Otherwise react to what"
    " they just said, the way a regular buyer does, and never with the same words twice. No number,"
    " no question, no thanks, no opinion on the price and no promise."
)


NOT_FOR_LESS = (
    "(Nobody heard that. You were not told to ask for less now, and you may offer nothing in"
    " return. Say it again in the same language, and ask only what the last reply of record_offer"
    " tells you.)"
)


A_PRICE = re.compile(r"₹\s?(\d+)|(\d+)\s?(?:रुपये|रुपए|रुपय|rupees?|rs\b)", re.IGNORECASE)
# Said by the model just after it had told a rival's price.
DENIES_THE_OFFER = re.compile(
    r"और कोई (?:दाम|भाव|ऑफ़र|ऑफर|दुकान)\S* (?:का नाम )?नहीं"
    r"|\bno other (?:price|offer)|not have another price",
    re.IGNORECASE,
)


GO_ON_THEN = {"Hindi": "जी, समझ गई।", "English": "I see."}


class Talker(Protocol):
    def chat(self, messages: list[dict[str, Any]], **options: Any) -> Any: ...


def agent_prompt(brief: AgentBrief | ConfirmBrief) -> str:
    name = "confirm_prompt.md" if isinstance(brief, ConfirmBrief) else "system_prompt.md"
    prompt = _fill((AGENT / name).read_text(encoding="utf-8"), brief)
    if isinstance(brief, ConfirmBrief) and NOBODY in prompt:
        # It once said "अपने ग्राहक has approved your offer" in English.
        prompt = prompt.replace(NOBODY, "your customer")
        prompt += '\nSpeak of them as "my customer" in English and "मेरे ग्राहक" in Hindi.\n'
    return prompt


def agent_greeting(brief: AgentBrief | ConfirmBrief) -> str:
    """The first words are fixed, so Dubash always says that it is an AI and records."""
    greetings = json.loads((AGENT / "greeting.json").read_text(encoding="utf-8"))
    # "जी" goes with a name.
    said = _fill(greetings[brief.start_language], brief).replace(f"{NOBODY} जी", NOBODY)
    return said.replace(NOBODY, "my customer") if brief.start_language == "English" else said


def _fill(text: str, brief: AgentBrief | ConfirmBrief) -> str:
    for name, value in brief.as_variables().items():
        text = text.replace("{{" + name + "}}", str(value))
    return text


def agent_tools(confirming: bool = False) -> list[dict[str, Any]]:
    name = "confirm_tools.json" if confirming else "tools.json"
    tools = json.loads((AGENT / name).read_text(encoding="utf-8"))
    if not confirming:
        # Only here, because a voice talk must not wait for more words before it speaks.
        offer = next(tool for tool in tools if tool["name"] == "record_offer")["parameters"]
        offer["properties"]["reaction"] = {"type": "string", "description": REACTION}
        offer["required"].append("reaction")
    return [{"type": "function", "function": tool} for tool in tools]


GOODBYE = {
    "Hindi": "आपके समय के लिए धन्यवाद। नमस्ते।",
    "English": "Thank you for your time. Goodbye.",
}


def _saves(confirmed: bool) -> SimpleNamespace:
    return _calls("record_offer", confirmed=confirmed)


def _calls(name: str, **values: Any) -> SimpleNamespace:
    """What the model sends when it uses a tool. This one is made by code."""
    save = SimpleNamespace(name=name, arguments=json.dumps(values))
    return SimpleNamespace(
        content="", tool_calls=[SimpleNamespace(id=new_id("saved"), function=save)]
    )


def _question(words: str) -> str:
    """The last question in these words, without the small differences."""
    asked = re.findall(r"[^.।!?]+\?", words)
    return " ".join(re.findall(r"[^\W_]+", asked[-1].lower())) if asked else ""


class TextSession:
    def __init__(
        self,
        settings: Settings,
        llm: Talker,
        brain: SupplierBrain,
        conversation_id: str,
        *,
        confirming: bool = False,
        stop: threading.Event | None = None,
    ) -> None:
        self._settings = settings
        self._llm = llm
        self._brain = brain
        self._id = conversation_id
        self._messages: list[dict[str, Any]] = []
        self._confirming = confirming
        self._stop = stop or threading.Event()
        self._tools = agent_tools(confirming)
        self._clock_ms = 0
        self._buyer = NOBODY
        self._facts = ""
        self._hung_up = False
        self.turns: list[Turn] = []

    def run(self) -> None:
        with talking():
            self._run()

    def _run(self) -> None:
        db = connect(self._settings.database_path)
        try:
            build = build_confirm_brief if self._confirming else build_brief
            brief = build(db, self._id)
            again = None if self._confirming else second_opening(db, self._id)
        finally:
            db.close()
        self._buyer = brief.user_name
        self._facts = "" if self._confirming else brief.shareable_facts
        self._messages = [
            {"role": "system", "content": agent_prompt(brief)},
            {"role": "user", "content": "(The supplier has answered.)"},
        ]
        ended_well = False
        greeting: str | None = agent_greeting(brief)
        if again:
            greeting = again[brief.start_language]
        if self._brain.card.behaviour.cuts_opening:
            greeting = " ".join(greeting.split()[:OPENING_WORDS]) + "..."
        self._messages.append({"role": "assistant", "content": greeting})
        try:
            while not self._stop.is_set():
                said, greeting = greeting or self._dubash(), None
                self._add_turn("dubash", said, language_of(said))
                if outcome_of(self._settings, self._id) or self._stop.is_set():
                    break
                reply = self._brain.reply_to(said)
                only_a_number = not any(map(str.isalpha, reply.say))
                heard_before = [turn.text for turn in self.turns if turn.speaker == "supplier"]
                language = (
                    reply.language if only_a_number else language_in_talk(reply.say, heard_before)
                )
                self._add_turn("supplier", reply.say, language)
                # Voice Agents hears which language is spoken. Text has to say it.
                heard = f"{reply.say}\n(Spoken in {language}.)"
                self._messages.append({"role": "user", "content": heard})
                if reply.goodbye:
                    self._hung_up = True
                    last = self._dubash()
                    if "?" in last:
                        # They have hung up, so nobody would answer a question.
                        last = GOODBYE[language]
                    self._add_turn("dubash", last, language_of(last))
                    break
            ended_well = not self._stop.is_set()
        finally:
            save_conversation(self._settings, self._id, self.turns, ended_well=ended_well)

    def _add_turn(self, speaker: str, text: str, language: str) -> None:
        start = self._clock_ms
        self._clock_ms += len(text) * MS_PER_CHARACTER
        self.turns.append(Turn(speaker, text, text, start, self._clock_ms, language))

    def _dubash(self) -> str:
        """Let Dubash use tools until it has something to say."""
        if goodbye := self._person_wanted():
            return goodbye
        spoken: list[str] = []
        corrected, wrong_at, asked_desk = 0, 0, False
        move = line = None
        for tries in range(MAX_TOOL_ROUNDS):
            if self._stop.is_set():
                break  # The user stopped the job, so nothing more is paid for.
            message = self._plain_yes(tries) or self._llm.chat(
                self._messages,
                model="sarvam-105b-conversations",
                max_tokens=800,
                reasoning_effort=None,
                tools=self._tools,
                conversation_id=self._id,
            )
            if message.content and not message.tool_calls and corrected < MOST_CORRECTIONS:
                known = big_numbers(" ".join(str(one.get("content")) for one in self._messages))
                wrong = big_numbers(message.content) - known
                human = HUMAN_CLAIM.search(message.content)
                orders = not self._confirming and ORDERS.search(message.content)
                fine = not self._confirming and calls_it_fine(message.content)
                early = self._confirming and says_confirmed(message.content) and not self._matched()
                comes = PROMISES_ITSELF.search(message.content)
                # The desk has just said what to ask, and it was not this.
                pushes = move and self._bargains_alone(message.content, move)
                if wrong or human or orders or fine or early or comes or pushes:
                    # The model misheard a price, such as 270 for 260. It must not be said.
                    wrong_at = wrong_at or len(self._messages)
                    corrected += 1
                    self._messages.append({"role": "assistant", "content": message.content})
                    self._messages.append(
                        {
                            "role": "user",
                            "content": WRONG_NUMBER.format(numbers=", ".join(sorted(wrong)))
                            if wrong
                            else ACTS_HUMAN
                            if human
                            else ORDERS_NOTHING
                            if orders
                            else NOT_CONFIRMED_YET
                            if early
                            else CANNOT_COME
                            if comes
                            else NOT_FOR_LESS
                            if pushes
                            else AGREES_NOTHING,
                        }
                    )
                    continue
            if (
                message.content
                and not (message.tool_calls or asked_desk or self._confirming)
                and (
                    self._asks_a_third_time(message.content)
                    or (move is None and self._bargains_alone(message.content))
                )
            ):
                # The model was stuck on one question, or bargained without the desk. The desk
                # knows how often it asked, and says how to go on.
                asked_desk, message = True, _saves(confirmed=False)
            # Voice Agents drops a draft when a tool is called, except for the goodbye.
            ending = [
                call.function.arguments
                for call in message.tool_calls or ()
                if call.function.name == "finish_conversation"
            ]
            if ending and self._leaves_too_early(ending[0]):
                # It once thanked a shop and left, with a price that was never read back.
                if not asked_desk:
                    asked_desk, ending, message = True, [], _saves(confirmed=False)
                elif line:
                    ending, message = [], SimpleNamespace(content=line, tool_calls=None)
            if message.content and (ending or not message.tool_calls):
                heard = self.turns[-1].text if self.turns else ""
                name = None if self._buyer == NOBODY else self._buyer
                plain = says_it_is_an_ai(message.content, heard, name)
                if not self._confirming:
                    plain = (
                        self._only_true(without_made_up_terms(plain, self._terms()), heard, name)
                        or GO_ON_THEN[language_of(plain)]
                    )
                message = SimpleNamespace(content=plain, tool_calls=message.tool_calls)
                if not ending:
                    spoken.append(message.content.strip())
            if not message.tool_calls:
                if corrected:
                    # Forget the wrong number, or it would look like one that was said.
                    del self._messages[wrong_at : wrong_at + 2 * corrected]
                self._messages.append({"role": "assistant", "content": message.content or ""})
                break
            self._messages.append(
                {
                    "role": "assistant",
                    "content": message.content or "",
                    "tool_calls": [
                        {
                            "id": call.id,
                            "type": "function",
                            "function": {
                                "name": call.function.name,
                                "arguments": call.function.arguments,
                            },
                        }
                        for call in message.tool_calls
                    ],
                }
            )
            ready = None
            for call in message.tool_calls:
                result = self._use_tool(call.function.name, call.function.arguments)
                ready, move = result.pop("ready", None), result.get("move")
                line = result.pop("line", None)
                self._messages.append(
                    {"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)}
                )
            if ending and message.content and outcome_of(self._settings, self._id):
                spoken.append(message.content.strip())
                break  # The goodbye has been said.
            if ready and len(message.tool_calls) == 1:
                if move in GOODBYES:
                    self._use_tool("finish_conversation", json.dumps({"outcome": GOODBYES[move]}))
                self._messages.append({"role": "assistant", "content": ready})
                spoken.append(ready)
                break
        return " ".join(spoken) or "..."

    def _person_wanted(self) -> str | None:
        """The first time is enough. The model once went on asking for the price."""
        last = self.turns[-1] if self.turns else None
        if last is None or last.speaker != "supplier" or not WANTS_PERSON.search(last.text):
            return None
        saved = self._use_tool("request_human", json.dumps({"reason": last.text}))
        done = self._use_tool("finish_conversation", json.dumps({"outcome": "human"}))
        if "error" in saved or "error" in done or not outcome_of(self._settings, self._id):
            return None
        name = self._buyer
        hindi = "मेरे ग्राहक" if name == NOBODY else f"{name} जी"
        buyer = hindi if last.language == "Hindi" else "my customer" if name == NOBODY else name
        return PERSON_WANTED[last.language or "English"].format(buyer=buyer)

    def _plain_yes(self, tries: int) -> SimpleNamespace | None:
        """A clear yes to the terms is saved by code. The model once heard three and saved none."""
        words = self.turns[-1].text if self.turns and self.turns[-1].speaker == "supplier" else ""
        if self._confirming:
            return None if tries or not words else self._agreed_order(words)
        if tries or not words or not agrees(words):
            return None
        if any(re.search(topic, words, re.IGNORECASE) for topic in TOPICS.values()):
            return None  # "Right, and the warranty is six months" may hold a new term.
        db = connect(self._settings.database_path)
        try:
            last = db.execute(
                "SELECT move FROM desk_moves WHERE conversation_id = ? ORDER BY rowid DESC LIMIT 1",
                (self._id,),
            ).fetchone()
        finally:
            db.close()
        if last is None or last["move"] != Move.REPEAT_BACK:
            return None
        return _saves(confirmed=True)

    def _agreed_order(self, words: str) -> SimpleNamespace | None:
        """The shop has just said yes to the order that was read out to it."""
        db = connect(self._settings.database_path)
        try:
            row = db.execute(
                "SELECT conversations.*, approvals.result FROM conversations"
                " JOIN approvals ON approvals.id = conversations.approval_id"
                " WHERE conversations.id = ?",
                (self._id,),
            ).fetchone()
            order = load_approved(db, row)
        finally:
            db.close()
        if row["result"] or answer_to_read_out(self._spoken(), order) != words:
            return None
        if not agrees_to_all(words, order):
            return None
        return _calls(
            "confirm_terms",
            price_rupees=order.price_paise / 100,
            quantity=order.quantity,
            delivery_date=order.day.isoformat(),
        )

    def _matched(self) -> bool:
        db = connect(self._settings.database_path)
        try:
            row = db.execute(
                "SELECT approvals.result FROM conversations JOIN approvals"
                " ON approvals.id = conversations.approval_id WHERE conversations.id = ?",
                (self._id,),
            ).fetchone()
        finally:
            db.close()
        return row is not None and row["result"] == "MATCH"

    def _terms(self) -> Terms:
        db = connect(self._settings.database_path)
        try:
            return load_terms(db, self._id)
        finally:
            db.close()

    def _only_true(self, text: str, heard: str, name: str | None) -> str:
        db = connect(self._settings.database_path)
        try:
            row = db.execute(
                "SELECT lowest_rival_told, (SELECT COUNT(*) FROM task_contacts WHERE"
                " task_id = conversations.task_id) AS shops FROM conversations WHERE id = ?",
                (self._id,),
            ).fetchone()
        finally:
            db.close()
        return only_what_is_true(
            text,
            heard,
            name,
            self._facts,
            others=row["shops"] > 1,
            rival_told=row["lowest_rival_told"] is not None,
        )

    def _leaves_too_early(self, arguments: str) -> bool:
        """Whether the desk still has a price to settle, and the shop is still there."""
        if self._confirming or self._hung_up:
            return False
        if (
            self.turns
            and self.turns[-1].speaker == "supplier"
            and ends_the_call(self.turns[-1].text)
        ):
            return False
        if not re.search(r'"(?:no_)?offer"', arguments or ""):
            return False  # Busy, a person is wanted, or no recording.
        db = connect(self._settings.database_path)
        try:
            open_price = db.execute(
                "SELECT 1 FROM offers WHERE conversation_id = ? AND valid = 1 AND price_paise > 0",
                (self._id,),
            ).fetchone()
            moves = [
                row["move"]
                for row in db.execute(
                    "SELECT move FROM desk_moves WHERE conversation_id = ?"
                    " ORDER BY rowid DESC LIMIT 2",
                    (self._id,),
                )
            ]
        finally:
            db.close()
        if not open_price or not moves or moves[0] in GOODBYES:
            return False
        # A shop that gave no answer twice will not give one now.
        return moves[0] == Move.ASK_LOWER or len(set(moves)) == len(moves)

    def _spoken(self) -> list[tuple[str, str]]:
        return [(turn.speaker, turn.text) for turn in self.turns]

    def _bargains_alone(self, words: str, move: str | None = None) -> bool:
        """Whether the model asks for less, or names an old, higher price, and the desk did not."""
        if self._confirming or move in (Move.ASK_LOWER, Move.MENTION_RIVAL):
            return False
        db = connect(self._settings.database_path)
        try:
            row = db.execute(
                "SELECT price_paise FROM offers WHERE conversation_id = ? AND valid = 1"
                " AND price_paise IS NOT NULL",
                (self._id,),
            ).fetchone()
        finally:
            db.close()
        if row is None:
            return False
        if asks_for_less(words) or DENIES_THE_OFFER.search(words):
            return True
        # "Is ₹180 your price?", after they had come down to 165. "Could you do 2900?"
        now = row["price_paise"] / 100
        prices = {float(a or b) for a, b in A_PRICE.findall(with_digits(words).replace(",", ""))}
        last = self.turns[-1].text if self.turns else ""
        return any(
            now / 2 < one < now * 2 and one != now and f"{one:g}" not in big_numbers(last)
            for one in prices
        )

    def _asks_a_third_time(self, words: str) -> bool:
        """The model once asked for the warranty five times, until the shop hung up."""
        question = _question(words)
        before = [_question(turn.text) for turn in self.turns if turn.speaker == "dubash"][-2:]
        if not question or before != [question, question]:
            return False
        db = connect(self._settings.database_path)
        try:
            return bool(
                db.execute(
                    "SELECT 1 FROM offers WHERE conversation_id = ? AND valid = 1"
                    " AND price_paise IS NOT NULL",
                    (self._id,),
                ).fetchone()
            )
        finally:
            db.close()

    def _use_tool(self, name: str, arguments: str) -> dict[str, Any]:
        db = connect(self._settings.database_path)
        try:
            values = json.loads(arguments)
            values |= {"conversation_id": self._id, "call_length": self._clock_ms // 1000}
            if name == "record_offer":
                # Here the real words are known, so the agent's memory of them is not needed.
                heard = [turn.text for turn in self.turns if turn.speaker == "supplier"]
                values["original_words"] = heard[-1] if heard else None
                values["earlier_words"] = heard[:-1]
                spoken = [turn.language for turn in self.turns if turn.speaker == "supplier"]
                values["language"] = spoken[-1] if spoken else None
            if name == "confirm_terms":
                values["turns"] = self._spoken()
            return run_tool(name, values, db, self._settings)
        except (json.JSONDecodeError, TypeError, ValidationError):
            return {"error": "The values were not readable. Try again."}
        except HTTPException as refused:
            return {"error": refused.detail}
        finally:
            db.close()
