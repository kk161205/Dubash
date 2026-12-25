"""Carries sound between Dubash and the supplier in real time, like a phone line.

Everything follows one clock of 20 millisecond ticks. The recording, the playback
and the sound sent to Sarvam all use it, so their times always agree.
"""

import asyncio
import logging
import math
import time
import wave
from array import array
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from sarvam_conv_ai_sdk import AsyncAudioInterface

from ..clock import now

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
TICK_MS = 20
SAMPLES = SAMPLE_RATE * TICK_MS // 1000
CHUNK = SAMPLES * 2
SILENCE = bytes(CHUNK)
# Dubash has finished speaking after this much quiet. Its sound ends with about half a
# second of silence, which counts too.
QUIET_MS = 400
# Sound with no sample above this is silence or faint noise.
LOUD = 500
# Dubash gives way after the supplier has spoken over it for this long. A short "haan"
# does not count.
GIVE_WAY_MS = 600
# After giving way, late pieces of the same sentence are dropped until the supplier has
# been quiet for this long, or until Sarvam reports the interruption.
STAY_QUIET_MS = 1000
# Nobody speaks faster than this, so it limits how much of a cut sentence was heard.
WORDS_PER_SECOND = 3.5
BYTES_PER_SECOND = SAMPLE_RATE * 2


@dataclass
class Utterance:
    """One stretch of Dubash's speech, measured by what was really played."""

    start_ms: int
    end_ms: int = 0
    played_bytes: int = 0
    received_bytes: int = 0
    interrupted: bool = False
    # Sarvam had already begun a new answer, so any new words belong to that one.
    replaced: bool = False
    started_at: datetime = field(default_factory=now)

    @property
    def heard_share(self) -> float:
        return self.played_bytes / self.received_bytes if self.received_bytes else 0.0


@dataclass
class OtherSound:
    """What arrived at another sample rate. It is measured, not played."""

    first_ms: int
    last_ms: int = 0
    pieces: int = 0
    sound_ms: int = 0
    loud_ms: int = 0
    # Loud pieces that arrived while Dubash was already speaking, so perhaps a copy.
    loud_while_speaking_ms: int = 0


@dataclass
class Spoken:
    """One thing the supplier said. It is `cut` if Dubash started to speak over it."""

    total_bytes: int
    # The supplier is interrupting on purpose, so it does not give way.
    on_purpose: bool = False
    start_ms: int | None = None
    end_ms: int = 0
    played_bytes: int = 0
    cut: bool = False
    # More sound is still on its way.
    open: bool = False

    @property
    def interrupted(self) -> bool:
        return self.cut

    @property
    def heard_share(self) -> float:
        return self.played_bytes / self.total_bytes if self.total_bytes else 0.0


def heard_words(text: str, speech: Utterance | Spoken) -> str:
    """The part of the text that was played. An estimate, cut at a whole word.

    Sarvam sends Dubash's sound little by little but its text early, and sometimes several
    versions of it. So the time played limits the words too, unless all the sound was there.
    """
    if not speech.interrupted:
        return text
    words = text.split()
    count = int(len(words) * speech.heard_share)
    if isinstance(speech, Utterance) or speech.open:
        seconds = speech.played_bytes / BYTES_PER_SECOND
        count = min(count, math.ceil(seconds * WORDS_PER_SECOND))
    return " ".join(words[:count])


def is_loud(audio: bytes | bytearray) -> bool:
    return max(map(abs, array("h", bytes(audio[: len(audio) // 2 * 2]))), default=0) > LOUD


class AudioBridge(AsyncAudioInterface):
    def __init__(
        self,
        recording: Path,
        on_finished: Callable[[Utterance], None] | None = None,
        on_sound: Callable[[bytes, bytes], None] | None = None,
        phone: Callable[[bytes], bytes] | None = None,
    ) -> None:
        self._recording = recording
        self._on_finished = on_finished
        self._on_sound = on_sound
        # Changes how the supplier sounds to Dubash and in the recording.
        self._phone = phone
        self._send: Callable[[bytes, int], Awaitable[None]] | None = None
        self._wave: wave.Wave_write | None = None
        self._loop: asyncio.Task[None] | None = None
        self._from_dubash = bytearray()
        self._from_supplier = bytearray()
        self._utterance: Utterance | None = None
        self._spoken: Spoken | None = None
        self._quiet_ms = 0
        self._last_sound_ms = 0
        self._overlap_ms = 0
        self._gave_way = False
        self._supplier_quiet_ms = 0
        # Dubash's first words play this long, even if the supplier speaks over them.
        self.must_play_ms = 0
        # The new answer, which waits until those words are over.
        self._next: bytearray | None = None
        self._ticks = 0
        self.other_sound: dict[int, OtherSound] = {}

    @property
    def position_ms(self) -> int:
        return self._ticks * TICK_MS

    @property
    def dubash_speaking(self) -> bool:
        return self._utterance is not None

    @property
    def supplier_speaking(self) -> bool:
        return self._spoken is not None

    @property
    def dubash_spoke_for_ms(self) -> int:
        """How long the current speech has been playing."""
        return self.position_ms - self._utterance.start_ms if self._utterance else 0

    @property
    def quiet_for_ms(self) -> int:
        """How long nobody has spoken."""
        if self.dubash_speaking or self.supplier_speaking:
            return 0
        return self.position_ms - self._last_sound_ms

    # What the SDK calls

    async def start(self, input_callback: Callable[[bytes, int], Awaitable[None]]) -> None:
        self.open(input_callback)
        self._loop = asyncio.create_task(self._run())

    async def stop(self) -> None:
        """Safe to call twice. The SDK does not call it when the connection drops."""
        if self._loop:
            self._loop.cancel()
            await asyncio.gather(self._loop, return_exceptions=True)
            self._loop = None
        self._next = None
        if self._utterance:
            self._finish_utterance(interrupted=bool(self._from_dubash))
        if self._spoken and (self._from_supplier or self._spoken.open):
            self._spoken.cut = True
            self._from_supplier.clear()
            self._spoken = None
        for rate, sound in self.other_sound.items():
            level = logging.WARNING if sound.loud_ms else logging.INFO
            logger.log(level, "Not played, at %d Hz: %s", rate, sound)
        self.other_sound = {}
        self._send = None
        if self._wave:
            self._wave.close()
            self._wave = None

    async def output(self, audio: bytes, sample_rate: int | None = None) -> None:
        """Sound from Dubash. It may arrive much faster than it is spoken."""
        if sample_rate not in (None, SAMPLE_RATE):
            self._measure(audio, sample_rate)
            return
        if self._gave_way:
            return
        if self._next is not None:
            self._next += audio
            return
        if self._utterance is None:
            if not is_loud(audio):
                return
            self._utterance = Utterance(start_ms=self.position_ms)
            if self._spoken and not self._spoken.on_purpose:
                self._spoken.cut = True
                self._from_supplier.clear()
                self._spoken = None
        self._utterance.received_bytes += len(audio)
        self._from_dubash += audio
        if is_loud(audio):
            self._quiet_ms = 0

    def _measure(self, audio: bytes, rate: int) -> None:
        """Voice Agents sends silence at 8,000 Hz between its sentences."""
        sound = self.other_sound.setdefault(rate, OtherSound(first_ms=self.position_ms))
        length = len(audio) // 2 * 1000 // rate
        sound.last_ms = self.position_ms
        sound.pieces += 1
        sound.sound_ms += length
        if is_loud(audio):
            sound.loud_ms += length
            if self.dubash_speaking:
                sound.loud_while_speaking_ms += length

    def interrupt(self) -> None:
        """Sarvam heard the supplier speak over Dubash. What comes next is a new answer."""
        self._gave_way = False
        if (left := self._must_still_play()) > 0:
            del self._from_dubash[left:]
            self._next = bytearray()
            return
        self._drop_the_rest()

    def _must_still_play(self) -> int:
        """How many bytes of the first words are left."""
        if not self._utterance:
            return 0
        return self.must_play_ms * BYTES_PER_SECOND // 1000 - self._utterance.played_bytes

    async def _start_next(self) -> None:
        audio, self._next = self._next, None
        self._utterance.replaced = True
        self._finish_utterance(interrupted=True)
        await self.output(bytes(audio), SAMPLE_RATE)

    def _drop_the_rest(self) -> None:
        self._overlap_ms = 0
        self._from_dubash.clear()
        if self._utterance:
            self._finish_utterance(interrupted=True)

    # What the supplier uses

    def say(self, audio: bytes, on_purpose: bool = False, more: bool = False) -> Spoken:
        """Play the supplier's speech: 16-bit mono at 16,000 Hz, without a WAV header.

        With `more`, the rest follows through `add`, and `end` closes it.
        """
        if self._spoken and (self._from_supplier or self._spoken.open):
            self._spoken.cut = True
        self._from_supplier = bytearray(audio)
        self._spoken = Spoken(len(audio), on_purpose, open=more)
        return self._spoken

    def add(self, spoken: Spoken, audio: bytes) -> None:
        """The next piece. It is dropped if the sentence was cut in the meantime."""
        if spoken is self._spoken:
            spoken.total_bytes += len(audio)
            self._from_supplier += audio

    def end(self, spoken: Spoken) -> None:
        if not spoken.cut:
            spoken.open = False

    # The clock

    def open(self, send: Callable[[bytes, int], Awaitable[None]]) -> None:
        self._recording.parent.mkdir(parents=True, exist_ok=True)
        self._wave = wave.open(str(self._recording), "wb")
        self._wave.setnchannels(2)
        self._wave.setsampwidth(2)
        self._wave.setframerate(SAMPLE_RATE)
        self._send = send

    async def tick(self) -> None:
        """Move both sides forward by 20 milliseconds."""
        left, played = self._take(self._from_dubash)
        right, said = self._take(self._from_supplier)
        supplier_loud = is_loud(right)
        if self._phone:
            right = self._phone(right)
        if self._wave:
            stereo = bytearray(CHUNK * 2)
            for byte in range(2):
                stereo[byte::4] = left[byte::2]
                stereo[2 + byte :: 4] = right[byte::2]
            self._wave.writeframesraw(bytes(stereo))
        if self._spoken and said:
            if self._spoken.start_ms is None:
                self._spoken.start_ms = self.position_ms
            self._spoken.played_bytes += said
            self._spoken.end_ms = self.position_ms + TICK_MS
        if self._spoken and not self._from_supplier and not self._spoken.open:
            self._spoken = None
        self._ticks += 1
        if is_loud(left) or supplier_loud:
            self._last_sound_ms = self.position_ms
        if self._utterance:
            self._utterance.played_bytes += played
            if is_loud(left):
                self._utterance.end_ms = self.position_ms
                self._quiet_ms = 0
            else:
                self._quiet_ms += TICK_MS
                over = self._quiet_ms >= QUIET_MS and not is_loud(self._from_dubash)
                if over and self._next is None:
                    self._from_dubash.clear()
                    self._finish_utterance(interrupted=False)
        if self._next is not None and not self._from_dubash:
            await self._start_next()
        self._give_way(bool(played), supplier_loud)
        if self._on_sound:
            self._on_sound(left, right)
        if self._send:
            try:
                await self._send(right, SAMPLES)
            except Exception as error:
                # The line is closed. Keep playing what Dubash has already sent.
                logger.info("Sarvam no longer takes sound: %s", error)
                self._send = None

    def _give_way(self, dubash: bool, supplier: bool) -> None:
        """Stop Dubash at once when it is spoken over. Sarvam takes a second or two."""
        self._supplier_quiet_ms = 0 if self._spoken else self._supplier_quiet_ms + TICK_MS
        if self._gave_way and self._supplier_quiet_ms >= STAY_QUIET_MS:
            self._gave_way = False
        if not self._spoken:
            self._overlap_ms = 0
        elif dubash and supplier:
            self._overlap_ms += TICK_MS
        if self._overlap_ms >= GIVE_WAY_MS and self._utterance and self._must_still_play() <= 0:
            self._gave_way = True
            self._drop_the_rest()

    @staticmethod
    def _take(queue: bytearray) -> tuple[bytes, int]:
        piece = bytes(queue[:CHUNK])
        del queue[:CHUNK]
        return piece.ljust(CHUNK, b"\0"), len(piece)

    def _finish_utterance(self, interrupted: bool) -> None:
        utterance, self._utterance = self._utterance, None
        self._quiet_ms = 0
        self.must_play_ms = 0
        utterance.interrupted = interrupted
        utterance.end_ms = utterance.end_ms or self.position_ms
        if self._on_finished:
            self._on_finished(utterance)

    async def _run(self) -> None:
        """Tick in real time. After a delay, catch up instead of drifting."""
        started, first = time.monotonic(), self._ticks
        try:
            while True:
                due = started + (self._ticks - first + 1) * TICK_MS / 1000
                await asyncio.sleep(max(0.0, due - time.monotonic()))
                await self.tick()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("The audio bridge stopped")
            raise
