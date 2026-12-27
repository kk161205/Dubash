"""The endpoints of the app's small window: listen, answer, and tell what happens."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field

from ..assistant import MOST_JOBS, MOST_LIKES, Assistant
from ..credits import SpendingRefused
from ..desk.jobs import Kind
from ..desk.terms import Needs
from ..languages import LANGUAGES, UserLanguage
from ..speech import MAX_LISTEN_SECONDS
from .deps import assistant, local_only, share_of

router = APIRouter(prefix="/api/assistant", dependencies=[Depends(local_only)])
Dubash = Annotated[Assistant, Depends(assistant)]
MOST_KEPT_LINES = 60
MAX_AUDIO_BYTES = 5 * 1024 * 1024


class Words(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


Short = Annotated[str, Field(max_length=120)]


class PastJob(BaseModel):
    item: Short
    quantity: int = Field(ge=1, le=1_000_000)
    job: Kind
    place: Short = ""
    limit: Short = ""
    best: Short = ""
    supplier: Short = ""
    day: Short = ""
    ended: Short = ""
    needs: Needs = Needs()
    facts: list[Annotated[str, Field(max_length=300)]] = Field(default=[], max_length=12)


class About(BaseModel):
    name: str = Field(default="", max_length=80)
    place: str = Field(default="", max_length=80)


class OldLine(BaseModel):
    who: Literal["you", "dubash"]
    text: str = Field(min_length=1, max_length=2000)
    language: str = Field(max_length=10)


class Memory(About):
    """What a visitor's own browser kept, because the website itself keeps nothing for long."""

    language: UserLanguage | None = None
    likes: list[Short] = Field(default=[], max_length=MOST_LIKES)
    jobs: list[PastJob] = Field(default=[], max_length=MOST_JOBS)
    # The talk that a restart cut off.
    lines: list[OldLine] = Field(default=[], max_length=MOST_KEPT_LINES)
    request: list[Annotated[str, Field(max_length=2100)]] = Field(default=[], max_length=40)
    working: bool = False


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


@router.post("/new")
def start_over(dubash: Dubash) -> dict[str, Any]:
    dubash.start_over()
    return dubash.as_json()


@router.post("/memory")
def bring_back(kept: Memory, dubash: Dubash) -> dict[str, Any]:
    """Fills only what is missing, so an old browser tab cannot undo what is newer."""
    known = dubash.memory()
    if not known["likes"] and not known["jobs"]:
        facts = {"name": kept.name, "place": kept.place, "language": kept.language or ""}
        dubash.remember(**{name: value for name, value in facts.items() if name not in known})
        dubash.restore(kept.likes, [job.model_dump() for job in kept.jobs])
    names = {language.code: name for name, language in LANGUAGES.items()}
    lines = [
        {"who": line.who, "text": line.text, "language": names.get(line.language, "English")}
        for line in kept.lines
    ]
    dubash.pick_up(lines, kept.request, kept.working)
    return dubash.as_json()


@router.delete("/memory")
def forget(dubash: Dubash) -> dict[str, Any]:
    dubash.forget()
    return dubash.as_json()
