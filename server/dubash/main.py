"""The Dubash server. Start it with `uvicorn --factory dubash.main:create_app`."""

from fastapi import FastAPI

from .api import status, tools
from .config import Settings, get_settings
from .credits import CreditGuard
from .db import create_tables


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    create_tables(settings.database_path)
    app = FastAPI(title="Dubash")
    app.state.settings = settings
    app.state.guard = CreditGuard(settings.database_path, settings)
    app.include_router(status.router)
    app.include_router(tools.router)
    return app
