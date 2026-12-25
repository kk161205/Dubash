"""The only place that calls Saaras (speech to text) and Bulbul (text to speech)."""

import base64
import math
from dataclasses import dataclass

from sarvamai import SarvamAI

from .credits import CreditGuard, bulbul_paise, saaras_paise

SPEECH_TO_TEXT_MODEL = "saaras:v4"
TEXT_TO_SPEECH_MODEL = "bulbul:v4-flash"
MAX_LISTEN_SECONDS = 30
MAX_SPEAK_CHARACTERS = 2500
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
