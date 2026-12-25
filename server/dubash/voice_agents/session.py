"""One live conversation between Dubash and a dummy supplier."""

import asyncio
import io
import logging
import math
import threading
import wave
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from typing import Any

from sarvam_conv_ai_sdk import AsyncSamvaadAgent, InteractionConfig, InteractionType
from sarvam_conv_ai_sdk.messages.types import Role, UserIdentifierType
from sarvam_conv_ai_sdk.tool import SarvamToolLanguageName

from ..api.tools import conversation_token
from ..clock import now, to_text
from ..config import Settings
from ..conversations.notice import gives_notice, notice_ms, notice_words, set_notice
from ..conversations.store import Turn, language_of, outcome_of, save_conversation
from ..conversations.text import agent_greeting
from ..credits import CreditGuard, NotConnected, voice_agents_paise
from ..db import connect
from ..desk.brief import AgentBrief, build_brief
from ..speech import SarvamSpeech
from ..suppliers.brain import SupplierBrain, SupplierReply
from .bridge import (
    BYTES_PER_SECOND,
    SAMPLE_RATE,
    WORDS_PER_SECOND,
    AudioBridge,
    Spoken,
    Utterance,
    heard_words,
)
from .phone import PhoneLine

logger = logging.getLogger(__name__)

CONNECT_SECONDS = 10
NOBODY_SPOKE_MS = 6000
GOODBYE_SECONDS = 4
# The longest that Dubash's last words may play after Sarvam closes the line.
LAST_WORDS_SECONDS = 10
HELLO = "Hello?"
# What the supplier's brain is told if Dubash waited without a word.
SILENT = "(silence)"
# Two pieces of Dubash's speech this close together are one sentence with a pause.
SAME_SENTENCE_MS = 1000
# A shorter sound after a cut greeting is not the rest of it.
REST_OF_GREETING_MS = 1500
# Start the supplier's voice once this much sound is here: 200 milliseconds.
START_BYTES = SAMPLE_RATE * 2 // 5
# A planned interruption starts this far into one of Dubash's sentences.
CUT_IN_AFTER_MS = 1500


class VoiceNotSetUp(Exception):
    pass


def join_words(before: str, after: str) -> str:
    """Sarvam often sends a longer version of the same sentence, so do not repeat it."""
    if after.startswith(before):
        return after
    if before.endswith(after):
        return before
    return f"{before} {after}"


def samples_from_wav(audio: bytes) -> bytes:
    with wave.open(io.BytesIO(audio)) as sound:
        shape = (sound.getnchannels(), sound.getsampwidth(), sound.getframerate())
        if shape != (1, 2, SAMPLE_RATE):
            raise ValueError(f"Expected 16-bit mono at {SAMPLE_RATE} Hz, got {shape}")
        return sound.readframes(sound.getnframes())


def make_config(settings: Settings, brief: AgentBrief) -> InteractionConfig:
    needed = {
        "SARVAM_ORG_ID": settings.sarvam_org_id,
        "SARVAM_WORKSPACE_ID": settings.sarvam_workspace_id,
        "SARVAM_APP_ID": settings.sarvam_app_id,
        "TOOL_SHARED_SECRET": settings.tool_shared_secret,
        "SARVAM_API_KEY": settings.voice_agents_key,
    }
    missing = [name for name, value in needed.items() if value is None]
    if missing:
        raise VoiceNotSetUp(f"Set these in .env first: {', '.join(missing)}")
    return InteractionConfig(
        user_identifier=brief.conversation_id,
        user_identifier_type=UserIdentifierType.CUSTOM,
        org_id=settings.sarvam_org_id,
        workspace_id=settings.sarvam_workspace_id,
        app_id=settings.sarvam_app_id,
        version=settings.sarvam_app_version,
        interaction_type=InteractionType.CALL,
        initial_language_name=SarvamToolLanguageName(brief.start_language),
        agent_variables={
            **{name: str(value) for name, value in brief.as_variables().items()},
            # Only the tools use this. The model does not see it.
            "tool_token": conversation_token(settings, brief.conversation_id),
        },
        sample_rate=SAMPLE_RATE,
    )


class VoiceSession:
    def __init__(
        self,
        settings: Settings,
        guard: CreditGuard,
        speech: SarvamSpeech,
        brain: SupplierBrain,
        speaker: str,
        conversation_id: str,
        make_agent: Callable[..., Any] = AsyncSamvaadAgent,
        stop: threading.Event | None = None,
        phone: bool = False,
    ) -> None:
        self._settings = settings
        self._guard = guard
        self._speech = speech
        self._brain = brain
        self._speaker = speaker
        self._id = conversation_id
        self._make_agent = make_agent
        self._stop = stop or threading.Event()
        self._recording = settings.data_path / "recordings" / f"{conversation_id}.wav"
        self._words: list[tuple[datetime, str]] = []
        self._greeting = ""
        self._greeting_ms = 0
        self._notice_ms = 0
        self._notice_heard: bool | None = None
        self._turns: list[Turn] = []
        self._spoken: list[tuple[Spoken, str, str]] = []
        self._last_reply: tuple[Spoken, SupplierReply] | None = None
        self._answered = False
        self._cut_ins: list[tuple[str, bytes]] = []
        self._cutting_in: str | None = None
        self._finished: asyncio.Queue[tuple[Utterance, str]] = asyncio.Queue()
        self.bridge = AudioBridge(
            self._recording,
            on_finished=self._on_finished,
            phone=PhoneLine() if phone else None,
        )

    async def run(self) -> None:
        """Talk until someone says goodbye, the line drops or the time limit is reached."""
        await self._prepare_cut_ins()
        db = connect(self._settings.database_path)
        try:
            brief = build_brief(db, self._id)
        finally:
            db.close()
        config = make_config(self._settings, brief)
        self._greeting = agent_greeting(brief)
        self._notice_ms = self.bridge.must_play_ms = notice_ms(self._greeting)
        limit = self._settings.max_conversation_seconds
        with self._guard.paid_request(
            "voice_agents", voice_agents_paise(limit), f"up to {limit} seconds", self._id
        ) as charge:
            agent = self._make_agent(
                api_key=self._settings.voice_agents_key,
                config=config,
                audio_interface=self.bridge,
                transcript_callback=self._on_transcript,
            )
            ended_well = False
            try:
                async with asyncio.timeout(limit):
                    await self._start(agent)
                    if not await agent.wait_for_connect(timeout=CONNECT_SECONDS):
                        raise ConnectionError("Sarvam Voice Agents did not answer.")
                    ended_well = await self._talk(agent)
            except TimeoutError:
                logger.info("Conversation %s reached its time limit", self._id)
                ended_well = True
            finally:
                await self._close(agent)
                self._take_finished()
                self._save(agent.get_interaction_id(), ended_well)
            seconds = max(1, -(-self.bridge.position_ms // 1000))
            charge.settle(voice_agents_paise(seconds), f"{seconds} seconds")

    async def _start(self, agent: Any) -> None:
        """Ask Sarvam for a connection. The SDK raises a plain Exception if it says no."""
        try:
            await agent.start()
        except Exception as error:
            hint = ""
            if str(error).endswith(("401", "403")):
                hint = (
                    " Voice Agents did not accept the key. Create a key on its own API Key"
                    " page and save it as SARVAM_VOICE_AGENTS_API_KEY in .env."
                )
            raise NotConnected(f"The conversation did not start: {error}.{hint}") from error

    async def _prepare_cut_ins(self) -> None:
        """Make the sound early, because an interruption cannot wait for it."""
        for line in self._brain.card.behaviour.cut_ins:
            self._cut_ins.append((line, await self._sound(line, "hi-IN")))

    def _on_finished(self, utterance: Utterance) -> None:
        """Take the words now, before any words of the next sentence arrive."""
        if utterance.replaced:
            self._finished.put_nowait((utterance, ""))
            return
        self._finished.put_nowait((utterance, self._spoken_words(utterance)))
        self._words.clear()

    def _spoken_words(self, utterance: Utterance) -> str:
        """When Dubash calls a tool, Sarvam drops the sentence it had begun to write.

        The text of that sentence still arrives, so leave out what came before the call.
        """
        db = connect(self._settings.database_path)
        try:
            called = db.execute(
                "SELECT MAX(created_at) FROM tool_requests"
                " WHERE conversation_id = ? AND created_at <= ?",
                (self._id, to_text(utterance.started_at)),
            ).fetchone()[0]
        finally:
            db.close()
        spoken = [text for came, text in self._words if not called or to_text(came) > called]
        joined = ""
        for text in spoken or [text for _, text in self._words]:
            joined = join_words(joined, text)
        return joined

    async def _on_transcript(self, message: Any) -> None:
        if message.role == Role.BOT:
            self._words.append((now(), message.content))

    async def _talk(self, agent: Any) -> bool:
        """Returns False if the line dropped before anyone said goodbye."""
        supplier = asyncio.create_task(self._supplier())
        interrupter = asyncio.create_task(self._interrupter())
        dropped = asyncio.create_task(agent.wait_for_disconnect())
        stopped = asyncio.create_task(self._wait_for_stop())
        try:
            await asyncio.wait({supplier, dropped, stopped}, return_when=asyncio.FIRST_COMPLETED)
            if supplier.done():
                supplier.result()
                return True
            if dropped.done():
                supplier.cancel()
                interrupter.cancel()
                await self._hear_last_words()
            return outcome_of(self._settings, self._id) is not None
        finally:
            tasks = (supplier, interrupter, dropped, stopped)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _hear_last_words(self) -> None:
        """Dubash says goodbye and hangs up, so its words may still be playing."""
        try:
            async with asyncio.timeout(LAST_WORDS_SECONDS):
                while self.bridge.dubash_speaking:
                    await asyncio.sleep(0.02)
        except TimeoutError:
            logger.info("Conversation %s: the last words were too long", self._id)

    async def _wait_for_stop(self) -> None:
        while not self._stop.is_set():
            await asyncio.sleep(0.2)

    def _take_finished(self) -> list[tuple[Utterance, str]]:
        """Save everything Dubash has finished saying, with the words that were heard."""
        taken = []
        while not self._finished.empty():
            utterance, text = self._finished.get_nowait()
            if not text and not utterance.played_bytes:
                continue
            if not text and (not self._turns or self._in_greeting(utterance)):
                text, heard = self._heard_greeting(utterance)
            elif not text and self._rest_of_greeting(utterance):
                text = " ".join(self._greeting.split()[len(notice_words(self._greeting)) :])
                heard = heard_words(text, utterance)
            else:
                heard = heard_words(text, utterance)
            taken.append((utterance, heard))
            if self._goes_on(utterance):
                last = self._turns[-1]
                last.text = join_words(last.text, text)
                last.heard_text = join_words(last.heard_text, heard)
                last.language = language_of(last.text) if last.text else None
                last.end_ms, last.interrupted = utterance.end_ms, utterance.interrupted
                self._check_notice()
                continue
            self._turns.append(
                Turn(
                    speaker="dubash",
                    language=language_of(text) if text else None,
                    text=text,
                    heard_text=heard,
                    start_ms=utterance.start_ms,
                    end_ms=utterance.end_ms,
                    interrupted=utterance.interrupted,
                )
            )
            self._check_notice()
        return taken

    def _check_notice(self) -> None:
        """A model cannot know which of its words were played, but the recording clock does."""
        heard = gives_notice([turn.heard_text for turn in self._turns])
        if heard == self._notice_heard:
            return
        self._notice_heard = heard
        db = connect(self._settings.database_path)
        try:
            set_notice(db, self._id, heard)
        finally:
            db.close()

    def _in_greeting(self, utterance: Utterance) -> bool:
        return (
            len(self._turns) == 1
            and self._turns[0].text == self._greeting
            and self._goes_on(utterance)
        )

    def _rest_of_greeting(self, utterance: Utterance) -> bool:
        """Sarvam may go on with its greeting after an interruption, again without text.

        It leaves out the sentence that was cut, so the notice does not count as said.
        """
        return (
            len(self._turns) == 1
            and self._turns[0].text == self._greeting
            and self._turns[0].interrupted
            and utterance.end_ms - utterance.start_ms >= REST_OF_GREETING_MS
        )

    def _heard_greeting(self, utterance: Utterance) -> tuple[str, str]:
        """Sarvam sends no text for the greeting, but its words are fixed.

        Whether the notice was heard matters, so count only what there was time to say.
        """
        words = self._greeting.split()
        self._greeting_ms += utterance.played_bytes * 1000 // BYTES_PER_SECOND
        count = math.ceil(self._greeting_ms / 1000 * WORDS_PER_SECOND)
        if not utterance.interrupted and count >= len(words) * 0.8:
            count = len(words)
        if self._greeting_ms >= self._notice_ms:
            count = max(count, len(notice_words(self._greeting)))
        return self._greeting, " ".join(words[:count])

    def _goes_on(self, utterance: Utterance) -> bool:
        """Dubash only paused, and the supplier said nothing in between."""
        if not self._turns or self._turns[-1].interrupted:
            return False
        end = self._turns[-1].end_ms
        return utterance.start_ms - end < SAME_SENTENCE_MS and not any(
            spoken.start_ms is not None and end <= spoken.start_ms <= utterance.start_ms
            for spoken, _, _ in self._spoken
        )

    async def _supplier(self) -> None:
        # What Dubash has said since the supplier's last answer.
        to_answer: list[str] = []
        back_at_ms: int | None = None
        while True:
            taken = self._take_finished()
            if back_at_ms is not None:
                # The supplier asked Dubash to wait, and is away from the phone.
                to_answer = self._not_cut_in(to_answer, taken)
                if self.bridge.position_ms < back_at_ms or self.bridge.dubash_speaking:
                    await asyncio.sleep(0.02)
                    continue
                back_at_ms, taken = None, []
                to_answer = to_answer or [SILENT]
            if self.bridge.dubash_speaking or not (taken or to_answer):
                if self.bridge.quiet_for_ms >= NOBODY_SPOKE_MS:
                    await self._speak(HELLO, "en-IN", "English")
                await asyncio.sleep(0.02)
                to_answer = self._not_cut_in(to_answer, taken)
                continue
            to_answer = self._not_cut_in(to_answer, taken)
            if not to_answer:
                continue
            self._tell_what_was_heard()
            reply = await asyncio.to_thread(self._brain.reply_to, " ".join(to_answer))
            spoken = await self._speak(reply.say, reply.language_code, reply.language)
            if spoken is None:
                # It was only a pause. Answer the whole sentence when it is complete.
                self._brain.take_back()
                continue
            to_answer = []
            self._answered = True
            self._last_reply = spoken, reply
            if reply.away_seconds:
                while self.bridge.supplier_speaking:
                    await asyncio.sleep(0.02)
                back_at_ms = self.bridge.position_ms + reply.away_seconds * 1000
            if reply.goodbye:
                while self.bridge.supplier_speaking:
                    await asyncio.sleep(0.05)
                await asyncio.sleep(GOODBYE_SECONDS)
                return

    def _tell_what_was_heard(self) -> None:
        """The supplier must not believe that it said words which Dubash spoke over."""
        if self._last_reply and self._last_reply[0].cut:
            spoken, reply = self._last_reply
            self._brain.was_cut(reply, heard_words(reply.say, spoken))
        self._last_reply = None

    def _not_cut_in(self, waiting: list[str], taken: list[tuple[Utterance, str]]) -> list[str]:
        """The words that still need an answer. Sound without any words needs none."""
        to_answer = list(waiting)
        for utterance, heard in taken:
            line, self._cutting_in = self._cutting_in, None
            if line and utterance.interrupted:
                # The supplier has already spoken. Now Dubash should answer it.
                self._brain.cut_in(" ".join(filter(None, (*to_answer, heard))), line)
                to_answer = []
            elif heard:
                to_answer.append(heard)
        return to_answer

    async def _interrupter(self) -> None:
        """Speak over Dubash on purpose, but not over its opening words unless the card says so."""
        while self._cut_ins:
            await asyncio.sleep(0.02)
            if (
                (self._answered or self._brain.card.behaviour.cuts_opening)
                and not self.bridge.supplier_speaking
                and self.bridge.dubash_spoke_for_ms >= CUT_IN_AFTER_MS
            ):
                line, sound = self._cut_ins.pop(0)
                self._cutting_in = line
                self._spoken.append((self.bridge.say(sound, on_purpose=True), line, "Hindi"))
                while self.bridge.dubash_speaking:
                    await asyncio.sleep(0.02)

    async def _sound(self, text: str, language_code: str) -> bytes:
        audio = await asyncio.to_thread(
            self._speech.speak,
            text,
            language_code=language_code,
            speaker=self._speaker,
            conversation_id=self._id,
        )
        return samples_from_wav(audio)

    async def _speak(self, text: str, language_code: str, language: str) -> Spoken | None:
        """Returns None, and says nothing, if Dubash has started to speak again."""
        pieces = self._live_sound(text, language_code)
        start = b""
        async for piece in pieces:
            start += piece
            if len(start) >= START_BYTES:
                break
        # Never speak over the supplier's own last sentence.
        while self.bridge.supplier_speaking and not self.bridge.dubash_speaking:
            await asyncio.sleep(0.02)
        if self.bridge.dubash_speaking or not self._finished.empty():
            return None
        spoken = self.bridge.say(start, more=True)
        self._spoken.append((spoken, text, language))
        try:
            async for piece in pieces:
                self.bridge.add(spoken, piece)
        finally:
            self.bridge.end(spoken)
        return spoken

    async def _live_sound(self, text: str, language_code: str) -> AsyncIterator[bytes]:
        """Bulbul's sound while it is still being made. The SDK's stream blocks, so a
        thread reads it."""
        loop = asyncio.get_running_loop()
        arrived: asyncio.Queue[bytes | Exception | None] = asyncio.Queue()

        def read() -> None:
            result: Exception | None = None
            try:
                for piece in self._speech.speak_live(
                    text,
                    language_code=language_code,
                    speaker=self._speaker,
                    conversation_id=self._id,
                ):
                    loop.call_soon_threadsafe(arrived.put_nowait, piece)
            except Exception as error:
                result = error
            loop.call_soon_threadsafe(arrived.put_nowait, result)

        reading = loop.run_in_executor(None, read)
        while (piece := await arrived.get()) is not None:
            if isinstance(piece, Exception):
                raise piece
            yield piece
        await reading

    async def _close(self, agent: Any) -> None:
        try:
            await agent.stop()
        except Exception:
            logger.exception("Could not close the Voice Agents connection cleanly")
        # The SDK skips this if the connection dropped on its own.
        await self.bridge.stop()

    def _save(self, interaction_id: str | None, ended_well: bool) -> None:
        save_conversation(
            self._settings,
            self._id,
            self.turns,
            ended_well=ended_well,
            interaction_id=interaction_id,
            recording=self._recording,
        )

    @property
    def turns(self) -> list[Turn]:
        """Everything said so far, in order."""
        supplier_turns = [
            Turn(
                speaker="supplier",
                # What was said, not what was planned. Shop Hindi may come out in either one.
                language=language_of(text) if any(map(str.isalpha, text)) else language,
                text=text,
                heard_text=heard_words(text, spoken),
                start_ms=spoken.start_ms,
                end_ms=spoken.end_ms,
                interrupted=spoken.cut,
            )
            for spoken, text, language in list(self._spoken)
            if spoken.start_ms is not None
        ]
        return sorted([*self._turns, *supplier_turns], key=lambda turn: turn.start_ms)
