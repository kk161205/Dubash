"""A cheap conversation in text. Sarvam 105B plays Dubash with its real prompt and tools.

It checks manners, bargaining and safety. It does not prove that the voice version works.
"""

import json
import re
import threading
from typing import Any, Protocol

from fastapi import HTTPException
from pydantic import ValidationError

from ..api.tools import run_tool
from ..config import PROGRAM, Settings
from ..db import connect
from ..desk.brief import NOBODY, AgentBrief, ConfirmBrief, build_brief, build_confirm_brief
from ..desk.offers import SENTENCES
from ..llm import talking
from ..numbers import with_digits
from ..suppliers.brain import SupplierBrain
from .store import Turn, language_of, outcome_of, save_conversation

AGENT = PROGRAM / "agent"
# How much of the greeting a supplier hears when it cuts in at once.
OPENING_WORDS = 3
MAX_TOOL_ROUNDS = 5
# Average speaking speed, used to give the turns believable times.
MS_PER_CHARACTER = 70
# The desk's last moves, and how the talk ends.
GOODBYES = {"HOLD": "offer", "DECLINE": "no_offer"}
WRONG_NUMBER = (
    "(Nobody heard that. Nobody has said {numbers}. Say it again in the same language, with the"
    " right number.)"
)


ACTS_HUMAN = (
    "(Nobody heard that. You are an AI, not a person or a buyer. You have not eaten and have no"
    " family. Say it again in the same language, and say kindly that you are an AI.)"
)
ORDERS = re.compile(
    r"ऑर्डर (?:ले|दे|कर|प्लेस कर) रह[ीे]|\border (?:de|le|kar) rahi\b"
    r"|\b(?:placing|taking) (?:an|the) order\b"
    r"|\bI(?:'d| would) like to order\b",
    re.IGNORECASE,
)
ORDERS_NOTHING = (
    "(Nobody heard that. Nothing is being ordered. You are only asking for the price. Say it again"
    " in the same language, without saying that you order.)"
)
AGREES = re.compile(
    r"\b(?:it'?s a deal|deal done|we agree|i agree|order is confirmed|i confirm the order"
    r"|we'?ll take it|i'?ll take it"
    r"|(?:rupees|price|rate)(?: is| sounds| seems)(?: very| quite)? (?:fine|good|fair|okay|ok))\b"
    r"|(?:बात|डील) पक्की|(?:पर|रुपये|रुपए|भाव|दाम|रेट)(?: तो| भी)? (?:ठीक|सही|अच्छ[ाे]) (?:है|हैं)"
    r"(?!\s*ना?\s*\?)|सौदा पक्का|ऑर्डर पक्का|ऑर्डर कन्फर्म कर",
    re.IGNORECASE,
)
AGREES_NOTHING = (
    "(Nobody heard that. You called a price fine or agreed to something. Only the buyer decides."
    " Say it again in the same language, without any opinion on the price.)"
)
# "मैं बायर हूँ" or "I am single". An AI must never let anybody think that it is a person.
HUMAN_CLAIM = re.compile(
    r"\bI(?:'m| am) (?:(?:not )?(?:single|married|hungry)|a (?:serious )?buyer|a person|human)\b"
    r"|\bI (?:have |'ve )?(?:eaten|had (?:my )?(?:lunch|dinner|breakfast))\b"
    r"|(?:खाना|नाश्ता|लंच) (?:हो गया|हो चुका|खा लिया|खा चुकी)"
    r"|(?:मेरी )?शादी (?:नहीं )?(?:हुई|हो गई|हो चुकी)|मैं (?:अभी )?(?:अकेली|शादीशुदा|कुँवारी)"
    r"|(?:buyer|खरीदार|ख़रीदार|बायर|ग्राहक|इंसान) (?:ही )?हूँ",
    re.IGNORECASE,
)


def big_numbers(text: str) -> set[str]:
    """Numbers of 100 or more, without commas. Prices are among them."""
    plain = re.sub(r"(?<=\d),(?=\d)", "", with_digits(text))
    return {number for number in re.findall(r"\d+", plain) if int(number) >= 100}


def calls_it_fine(text: str) -> bool:
    """ "695 रुपये ठीक हैं" sounds like a yes. A question about it does not."""
    return any(
        AGREES.search(sentence) and not sentence.endswith("?")
        for sentence in SENTENCES.findall(text)
    )


class Talker(Protocol):
    def chat(self, messages: list[dict[str, Any]], **options: Any) -> Any: ...


def agent_prompt(brief: AgentBrief | ConfirmBrief) -> str:
    name = "confirm_prompt.md" if isinstance(brief, ConfirmBrief) else "system_prompt.md"
    return _fill((AGENT / name).read_text(encoding="utf-8"), brief)


def agent_greeting(brief: AgentBrief | ConfirmBrief) -> str:
    """The first words are fixed, so Dubash always says that it is an AI and records."""
    greetings = json.loads((AGENT / "greeting.json").read_text(encoding="utf-8"))
    # "जी" goes with a name.
    return _fill(greetings[brief.start_language], brief).replace(f"{NOBODY} जी", NOBODY)


def _fill(text: str, brief: AgentBrief | ConfirmBrief) -> str:
    for name, value in brief.as_variables().items():
        text = text.replace("{{" + name + "}}", str(value))
    return text


def agent_tools(confirming: bool = False) -> list[dict[str, Any]]:
    name = "confirm_tools.json" if confirming else "tools.json"
    tools = json.loads((AGENT / name).read_text(encoding="utf-8"))
    return [{"type": "function", "function": tool} for tool in tools]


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
        self.turns: list[Turn] = []

    def run(self) -> None:
        with talking():
            self._run()

    def _run(self) -> None:
        db = connect(self._settings.database_path)
        try:
            build = build_confirm_brief if self._confirming else build_brief
            brief = build(db, self._id)
        finally:
            db.close()
        self._messages = [
            {"role": "system", "content": agent_prompt(brief)},
            {"role": "user", "content": "(The supplier has answered.)"},
        ]
        ended_well = False
        greeting: str | None = agent_greeting(brief)
        if self._brain.card.behaviour.cuts_opening:
            greeting = " ".join(greeting.split()[:OPENING_WORDS]) + "..."
        self._messages.append({"role": "assistant", "content": greeting})
        try:
            while not self._stop.is_set():
                said, greeting = greeting or self._dubash(), None
                self._add_turn("dubash", said, language_of(said))
                if outcome_of(self._settings, self._id):
                    break
                reply = self._brain.reply_to(said)
                only_a_number = not any(map(str.isalpha, reply.say))
                language = reply.language if only_a_number else language_of(reply.say)
                self._add_turn("supplier", reply.say, language)
                # Voice Agents hears which language is spoken. Text has to say it.
                heard = f"{reply.say}\n(Spoken in {language_of(reply.say)}.)"
                self._messages.append({"role": "user", "content": heard})
                if reply.goodbye:
                    last = self._dubash()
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
        spoken: list[str] = []
        corrected, wrong_at = False, 0
        for _ in range(MAX_TOOL_ROUNDS):
            message = self._llm.chat(
                self._messages,
                model="sarvam-105b-conversations",
                max_tokens=800,
                reasoning_effort=None,
                tools=self._tools,
                conversation_id=self._id,
            )
            if message.content and not message.tool_calls and not corrected:
                known = big_numbers(" ".join(str(one.get("content")) for one in self._messages))
                wrong = big_numbers(message.content) - known
                human = HUMAN_CLAIM.search(message.content)
                orders = not self._confirming and ORDERS.search(message.content)
                agrees = not self._confirming and calls_it_fine(message.content)
                if wrong or human or orders or agrees:
                    # The model misheard a price, such as 270 for 260. It must not be said.
                    corrected, wrong_at = True, len(self._messages)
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
                            else AGREES_NOTHING,
                        }
                    )
                    continue
            # Voice Agents drops a draft when a tool is called, except for the goodbye.
            ending = any(c.function.name == "finish_conversation" for c in message.tool_calls or ())
            if message.content and not message.tool_calls:
                spoken.append(message.content.strip())
            if not message.tool_calls:
                if corrected:
                    # Forget the wrong number, or it would look like one that was said.
                    del self._messages[wrong_at : wrong_at + 2]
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
            ready = move = None
            for call in message.tool_calls:
                result = self._use_tool(call.function.name, call.function.arguments)
                ready, move = result.pop("ready", None), result.get("move")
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

    def _use_tool(self, name: str, arguments: str) -> dict[str, Any]:
        db = connect(self._settings.database_path)
        try:
            values = json.loads(arguments)
            values |= {"conversation_id": self._id, "call_length": self._clock_ms // 1000}
            if name == "record_offer":
                # Here the real words are known, so the agent's memory of them is not needed.
                heard = [turn.text for turn in self.turns if turn.speaker == "supplier"]
                values["original_words"] = heard[-1] if heard else None
            return run_tool(name, values, db, self._settings)
        except (json.JSONDecodeError, TypeError, ValidationError):
            return {"error": "The values were not readable. Try again."}
        except HTTPException as refused:
            return {"error": refused.detail}
        finally:
            db.close()
