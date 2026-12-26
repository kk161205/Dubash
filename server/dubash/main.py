"""The Dubash server. Start it with `uvicorn --factory dubash.main:create_app`."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from sarvamai import SarvamAI

from .api import status, tasks, tools
from .config import PROGRAM, Settings, get_settings
from .conversations.manager import ConversationManager
from .credits import CreditGuard
from .db import create_tables
from .documents import SarvamDocuments
from .keep_awake import KeepAwake
from .llm import SarvamLLM
from .speech import SarvamSpeech
from .translate import SarvamTranslate
from .visitors import Visitors

# What `npm run build` makes. With it, the server alone is the whole app.
WEB = PROGRAM / "web" / "dist"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    create_tables(settings.database_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.manager.recover()
        app.state.manager.watch()
        stay_awake = KeepAwake(settings.render_external_url) if settings.public_demo else None
        yield
        if stay_awake:
            stay_awake.close()
        app.state.manager.close()
        if app.state.visitors:
            app.state.visitors.close()

    # No API pages: the tools address is public while a voice conversation runs.
    app = FastAPI(title="Dubash", lifespan=lifespan, openapi_url=None)
    guard = CreditGuard(settings.database_path, settings)
    app.state.settings = settings
    app.state.guard = guard
    app.state.llm = app.state.speech = app.state.translator = app.state.documents = None
    if settings.sarvam_api_key:
        client = SarvamAI(api_subscription_key=settings.sarvam_api_key.get_secret_value())
        app.state.llm = SarvamLLM(client, guard)
        app.state.speech = SarvamSpeech(client, guard)
        app.state.translator = SarvamTranslate(client, guard)
        app.state.documents = SarvamDocuments(client, guard)
    app.state.manager = ConversationManager(
        settings, guard, app.state.llm, app.state.speech, translator=app.state.translator
    )
    app.state.visitors = None
    if settings.public_demo:
        # Strangers use this server, so it never holds paid voice conversations.
        settings.live_voice_enabled = False
        app.state.visitors = Visitors(
            settings, guard, app.state.llm, app.state.speech, app.state.translator
        )
    app.include_router(status.router)
    app.include_router(tasks.router)
    if not settings.public_demo:
        app.include_router(tools.router)
    if WEB.is_dir():
        app.mount("/", StaticFiles(directory=WEB, html=True))
    return app
