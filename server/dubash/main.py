"""The Dubash server. Start it with `uvicorn --factory dubash.main:create_app`."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.requests import HTTPConnection
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sarvamai import SarvamAI

from .api import assistant as assistant_api
from .api import calls, status, tasks, tools
from .api.deps import LOCAL_NAMES
from .assistant import make_assistant
from .config import PROGRAM, Settings, get_settings
from .conversations.manager import ConversationManager
from .credits import CreditGuard
from .db import create_tables
from .documents import SarvamDocuments
from .finder.saved import SavedShops
from .finder.web import WebSearch
from .keep_awake import KeepAwake
from .llm import SarvamLLM
from .speech import SarvamSpeech
from .translate import SarvamTranslate
from .visitors import Visitors

# What `npm run build` makes. With it, the server alone is the whole app.
WEB = PROGRAM / "web" / "dist"


class LocalPages(StaticFiles):
    """The pages, for this computer only. The tools address of a voice conversation is public."""

    async def __call__(self, scope, receive, send) -> None:
        if HTTPConnection(scope).url.hostname in LOCAL_NAMES:
            await super().__call__(scope, receive, send)
        else:
            await PlainTextResponse("Not found", 404)(scope, receive, send)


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
    app.state.search = WebSearch(
        settings.tavily_api_key,
        saved=SavedShops(settings.data_path / "shops.json"),
        exa_key=settings.exa_api_key,
    )
    if settings.sarvam_api_key:
        client = SarvamAI(api_subscription_key=settings.sarvam_api_key.get_secret_value())
        app.state.llm = SarvamLLM(client, guard)
        app.state.speech = SarvamSpeech(client, guard)
        app.state.translator = SarvamTranslate(client, guard)
        app.state.documents = SarvamDocuments(client, guard)
    app.state.manager = ConversationManager(
        settings, guard, app.state.llm, app.state.speech, translator=app.state.translator
    )
    search = app.state.search if app.state.search.has_key else None
    app.state.assistant = make_assistant(
        settings, app.state.manager, app.state.llm, search, app.state.speech, app.state.translator
    )
    app.state.visitors = None
    if settings.public_demo:
        # Strangers use this server, so it never holds paid voice conversations.
        settings.live_voice_enabled = False
        app.state.visitors = Visitors(
            settings,
            guard,
            app.state.llm,
            app.state.speech,
            app.state.translator,
            search=search,
        )
    app.include_router(status.router)
    app.include_router(tasks.router)
    app.include_router(assistant_api.router)
    if not settings.public_demo:
        app.include_router(tools.router)
        app.include_router(calls.router)
    if WEB.is_dir():
        pages = StaticFiles if settings.public_demo else LocalPages
        app.mount("/", pages(directory=WEB, html=True))
    return app
