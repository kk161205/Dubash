"""The only place that calls Saaras (speech to text) and Bulbul (text to speech)."""

import base64
import math
from collections.abc import Iterator
from dataclasses import dataclass

from sarvamai import SarvamAI

from .credits import CreditGuard, bulbul_paise, saaras_paise

SPEECH_TO_TEXT_MODEL = "saaras:v4"
TEXT_TO_SPEECH_MODEL = "bulbul:v4-flash"
MAX_LISTEN_SECONDS = 30
MAX_SPEAK_CHARACTERS = 2500
WAV_HEADER_BYTES = 44
SAMPLE_RATE = 16000


@dataclass(frozen=True)
class Heard:
    text: str
    language_code: str | None


class SarvamSpeech:
    def __init__(self, client: SarvamAI, guard: CreditGuard) -> None:
        self._client = client
        self._guard = guard

    def listen(self, audio: bytes, filename: str, seconds: float) -> Heard:
        """Turn up to 30 seconds of the user's speech into text with Saaras."""
        if not 0 < seconds <= MAX_LISTEN_SECONDS:
            raise ValueError(f"Speech must be at most {MAX_LISTEN_SECONDS} seconds long.")
        whole = math.ceil(seconds)
        with self._guard.paid_request("saaras", saaras_paise(whole), f"{whole} seconds"):
            reply = self._client.speech_to_text.transcribe(
                file=(filename, audio),
                model=SPEECH_TO_TEXT_MODEL,
                mode="transcribe",
                language_code="unknown",
            )
        return Heard(reply.transcript, reply.language_code)

    def speak(
        self, text: str, *, language_code: str, speaker: str, conversation_id: str | None = None
    ) -> bytes:
        """Return WAV audio spoken by Bulbul."""
        if not text.strip() or len(text) > MAX_SPEAK_CHARACTERS:
            raise ValueError(f"Text must have 1 to {MAX_SPEAK_CHARACTERS} characters.")
        with self._guard.paid_request(
            "bulbul", bulbul_paise(len(text)), f"{len(text)} characters", conversation_id
        ):
            reply = self._client.text_to_speech.convert(
                text=text,
                language_code=language_code,
                speaker=speaker,
                model=TEXT_TO_SPEECH_MODEL,
                speech_sample_rate=SAMPLE_RATE,
                output_audio_codec="wav",
            )
        return base64.b64decode(reply.audios[0])

    def speak_live(
        self, text: str, *, language_code: str, speaker: str, conversation_id: str | None = None
    ) -> Iterator[bytes]:
        """Bulbul's sound as it is made: 16-bit mono without a header.

        The first piece comes much sooner than the whole sentence.
        """
        if not text.strip() or len(text) > MAX_SPEAK_CHARACTERS:
            raise ValueError(f"Text must have 1 to {MAX_SPEAK_CHARACTERS} characters.")
        with self._guard.paid_request(
            "bulbul", bulbul_paise(len(text)), f"{len(text)} characters", conversation_id
        ):
            pieces = self._client.text_to_speech.convert_stream(
                text=text,
                language_code=language_code,
                speaker=speaker,
                model=TEXT_TO_SPEECH_MODEL,
                speech_sample_rate=SAMPLE_RATE,
                output_audio_codec="linear16",
            )
            first, left_over = True, b""
            for piece in pieces:
                piece = left_over + piece
                if first and len(piece) < WAV_HEADER_BYTES:
                    left_over = piece
                    continue
                if first and piece.startswith(b"RIFF"):
                    piece = piece[WAV_HEADER_BYTES:]
                first = False
                # A sample has two bytes, and a piece may end in the middle of one.
                whole = len(piece) // 2 * 2
                left_over = piece[whole:]
                if whole:
                    yield piece[:whole]
