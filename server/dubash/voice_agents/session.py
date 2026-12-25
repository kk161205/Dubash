"""One live conversation between Dubash and a dummy supplier."""

import asyncio
import io
import logging
import wave
from collections.abc import Callable
from typing import Any

from sarvam_conv_ai_sdk import AsyncSamvaadAgent, InteractionConfig, InteractionType
from sarvam_conv_ai_sdk.messages.types import Role, UserIdentifierType
from sarvam_conv_ai_sdk.tool import SarvamToolLanguageName

from ..clock import now, to_text
from ..config import Settings
from ..credits import CreditGuard, voice_agents_paise
from ..db import connect, new_id, transaction
from ..desk.brief import AgentBrief, build_brief
from ..speech import SarvamSpeech
from ..suppliers.brain import SupplierBrain
from .bridge import SAMPLE_RATE, AudioBridge, Utterance, heard_words

logger = logging.getLogger(__name__)

CONNECT_SECONDS = 10
NOBODY_SPOKE_MS = 6000
GOODBYE_SECONDS = 4
HELLO = "Hello?"


class VoiceNotSetUp(Exception):
    pass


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
        "SARVAM_APP_VERSION": settings.sarvam_app_version,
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
        agent_variables=brief.as_variables(),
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
    ) -> None:
        self._settings = settings
        self._guard = guard
        self._speech = speech
        self._brain = brain
        self._speaker = speaker
        self._id = conversation_id
        self._make_agent = make_agent
        self._recording = settings.data_path / "recordings" / f"{conversation_id}.wav"
        self._words: list[str] = []
        self._turns: list[dict[str, Any]] = []
        self._finished: asyncio.Queue[Utterance] = asyncio.Queue()
        self.bridge = AudioBridge(self._recording, on_finished=self._finished.put_nowait)

    async def run(self) -> None:
        """Talk until someone says goodbye, the line drops or the time limit is reached."""
        db = connect(self._settings.database_path)
        try:
            brief = build_brief(db, self._id)
        finally:
            db.close()
        config = make_config(self._settings, brief)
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
                    await agent.start()
                    if not await agent.wait_for_connect(timeout=CONNECT_SECONDS):
                        raise ConnectionError("Sarvam Voice Agents did not answer.")
                    ended_well = await self._talk(agent)
            except TimeoutError:
                logger.info("Conversation %s reached its time limit", self._id)
                ended_well = True
            finally:
                await self._close(agent)
                self._save(agent.get_interaction_id(), ended_well)
            seconds = max(1, -(-self.bridge.position_ms // 1000))
            charge.settle(voice_agents_paise(seconds), f"{seconds} seconds")

    async def _on_transcript(self, message: Any) -> None:
        if message.role == Role.BOT:
            self._words.append(message.content)

    async def _talk(self, agent: Any) -> bool:
        """Returns False if the line dropped before anyone said goodbye."""
        supplier = asyncio.create_task(self._supplier())
        dropped = asyncio.create_task(agent.wait_for_disconnect())
        try:
            await asyncio.wait({supplier, dropped}, return_when=asyncio.FIRST_COMPLETED)
            if supplier.done():
                supplier.result()
                return True
            return self._outcome() is not None
        finally:
            for task in (supplier, dropped):
                task.cancel()
            await asyncio.gather(supplier, dropped, return_exceptions=True)

    async def _supplier(self) -> None:
        while True:
            try:
                async with asyncio.timeout(NOBODY_SPOKE_MS / 1000):
                    utterance = await self._finished.get()
            except TimeoutError:
                if not (self.bridge.dubash_speaking or self.bridge.supplier_speaking):
                    await self._speak(HELLO, "en-IN", "English")
                continue
            text = " ".join(self._words)
            self._words.clear()
            heard = heard_words(text, utterance)
            self._turns.append(
                {
                    "speaker": "dubash",
                    "language": None,
                    "text": text,
                    "heard_text": heard,
                    "start_ms": utterance.start_ms,
                    "end_ms": utterance.end_ms,
                    "interrupted": utterance.interrupted,
                }
            )
            if utterance.interrupted and self.bridge.supplier_speaking:
                continue
            reply = await asyncio.to_thread(self._brain.reply_to, heard)
            await self._speak(reply.say, reply.language_code, reply.language)
            if reply.goodbye:
                while self.bridge.supplier_speaking:
                    await asyncio.sleep(0.05)
                await asyncio.sleep(GOODBYE_SECONDS)
                return

    async def _speak(self, text: str, language_code: str, language: str) -> None:
        audio = await asyncio.to_thread(
            self._speech.speak,
            text,
            language_code=language_code,
            speaker=self._speaker,
            conversation_id=self._id,
        )
        sound = samples_from_wav(audio)
        # If Dubash started again while the supplier was thinking, let it finish.
        while self.bridge.dubash_speaking:
            await asyncio.sleep(0.02)
        start = self.bridge.position_ms
        self.bridge.say(sound)
        self._turns.append(
            {
                "speaker": "supplier",
                "language": language,
                "text": text,
                "heard_text": text,
                "start_ms": start,
                "end_ms": start + len(sound) * 1000 // (SAMPLE_RATE * 2),
                "interrupted": False,
            }
        )

    async def _close(self, agent: Any) -> None:
        try:
            await agent.stop()
        except Exception:
            logger.exception("Could not close the Voice Agents connection cleanly")
        # The SDK skips this if the connection dropped on its own.
        await self.bridge.stop()

    def _outcome(self) -> str | None:
        db = connect(self._settings.database_path)
        try:
            return db.execute(
                "SELECT outcome FROM conversations WHERE id = ?", (self._id,)
            ).fetchone()[0]
        finally:
            db.close()

    def _save(self, interaction_id: str | None, ended_well: bool) -> None:
        if self._outcome() == "recording_refused":
            self._recording.unlink(missing_ok=True)
            return
        db = connect(self._settings.database_path)
        try:
            with transaction(db):
                db.execute(
                    "UPDATE conversations SET sarvam_interaction_id = ?, recording_path = ?,"
                    " ended_at = COALESCE(ended_at, ?),"
                    " state = CASE state WHEN 'live' THEN ? ELSE state END WHERE id = ?",
                    (
                        interaction_id,
                        self._recording.relative_to(self._settings.data_path).as_posix()
                        if self._recording.exists()
                        else None,
                        to_text(now()),
                        "finished" if ended_well else "interrupted",
                        self._id,
                    ),
                )
                db.executemany(
                    "INSERT INTO turns (id, conversation_id, speaker, language, text, heard_text,"
                    " start_ms, end_ms, interrupted) VALUES (:id, :conversation_id, :speaker,"
                    " :language, :text, :heard_text, :start_ms, :end_ms, :interrupted)",
                    [
                        {"id": new_id("turn"), "conversation_id": self._id, **turn}
                        for turn in self._turns
                    ],
                )
        finally:
            db.close()
