"""Shared pieces for the endpoints."""

import sqlite3
from collections.abc import Iterator
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request

from ..config import Settings
from ..credits import CreditGuard
from ..db import connect

LOCAL_NAMES = {"localhost", "127.0.0.1", "::1"}


def local_only(request: Request) -> None:
    """The web app's endpoints answer this computer only.

    Sarvam reaches `/tools` through a public address, and nobody may use that address
    to approve deals or spend credits. Other websites may not do so either.
    """
    origin = request.headers.get("origin")
    if request.url.hostname not in LOCAL_NAMES or (
        origin and urlsplit(origin).hostname not in LOCAL_NAMES
    ):
        raise HTTPException(403, "Open Dubash on the computer that runs it.")


def settings(request: Request) -> Settings:
    return request.app.state.settings


def guard(request: Request) -> CreditGuard:
    return request.app.state.guard


def database(config: Annotated[Settings, Depends(settings)]) -> Iterator[sqlite3.Connection]:
    db = connect(config.database_path)
    try:
        yield db
    finally:
        db.close()


Config = Annotated[Settings, Depends(settings)]
Database = Annotated[sqlite3.Connection, Depends(database)]
Guard = Annotated[CreditGuard, Depends(guard)]
