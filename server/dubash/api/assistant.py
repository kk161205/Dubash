"""The endpoints of the app's small window: listen, answer, and tell what happens."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field

from ..assistant import Assistant
from ..credits import SpendingRefused
from ..languages import LANGUAGES
from ..speech import MAX_LISTEN_SECONDS
from .deps import assistant, local_only, share_of

router = APIRouter(prefix="/api/assistant", dependencies=[Depends(local_only)])
Dubash = Annotated[Assistant, Depends(assistant)]
MAX_AUDIO_BYTES = 5 * 1024 * 1024


class Words(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class About(BaseModel):
    name: str = Field(default="", max_length=80)
    place: str = Field(default="", max_length=80)


@router.get("")
def now(dubash: Dubash) -> dict[str, Any]:
    return dubash.as_json()


@router.post("/say")
def say(words: Words, dubash: Dubash) -> dict[str, Any]:
    dubash.hear(words.text)
    return dubash.as_json()


@router.post("/hear", dependencies=[share_of("speech")])
def hear(
    dubash: Dubash, audio: Annotated[UploadFile, File()], seconds: Annotated[float, Form()]
) -> dict[str, Any]:
    if not 0 < seconds <= MAX_LISTEN_SECONDS:
        raise HTTPException(422, f"Speak for at most {MAX_LISTEN_SECONDS} seconds.")
    sound = audio.file.read(MAX_AUDIO_BYTES + 1)
    if len(sound) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "The recording is too large.")
    try:
        heard = dubash.speech.listen(sound, audio.filename or "words.webm", seconds)
    except SpendingRefused as refused:
        raise HTTPException(402, str(refused)) from None
    dubash.hear(heard.text)
    return {**dubash.as_json(), "heard": heard.text}


@router.get("/voice/{number}", dependencies=[share_of("voice")])
def voice(number: int, dubash: Dubash) -> Response:
    """The newest line, spoken by Bulbul. An older one is not worth saying any more."""
    line = dubash.line
    if number != line.number or not line.text:
        raise HTTPException(404, "This was said already.")
    language = LANGUAGES[line.language]
    try:
        sound = dubash.speech.speak(line.text, language_code=language.code, speaker=language.voice)
    except SpendingRefused as refused:
        raise HTTPException(402, str(refused)) from None
    return Response(sound, media_type="audio/wav", headers={"Cache-Control": "no-store"})


@router.post("/about")
def about(facts: About, dubash: Dubash) -> dict[str, str]:
    dubash.remember(name=facts.name, place=facts.place)
    return dubash.about()
