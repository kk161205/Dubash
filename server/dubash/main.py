"""The Dubash server. Start it with `uvicorn --factory dubash.main:create_app`."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sarvamai import SarvamAI

from .api import status, tasks, tools
from .config import Settings, get_settings
from .conversations.manager import ConversationManager
from .credits import CreditGuard
from .db import create_tables
from .llm import SarvamLLM
from .speech import SarvamSpeech


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    create_tables(settings.database_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.manager.recover()
        app.state.manager.watch()
        yield
        app.state.manager.close()

    # No API pages: the tools address is public while a voice conversation runs.
    app = FastAPI(title="Dubash", lifespan=lifespan, openapi_url=None)
    guard = CreditGuard(settings.database_path, settings)
    app.state.settings = settings
    app.state.guard = guard
    app.state.llm = app.state.speech = None
    if settings.sarvam_api_key:
        client = SarvamAI(api_subscription_key=settings.sarvam_api_key.get_secret_value())
        app.state.llm = SarvamLLM(client, guard)
        app.state.speech = SarvamSpeech(client, guard)
    app.state.manager = ConversationManager(settings, guard, app.state.llm, app.state.speech)
    app.include_router(status.router)
    app.include_router(tasks.router)
    app.include_router(tools.router)
    return app
