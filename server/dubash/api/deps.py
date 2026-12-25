"""Shared pieces for the endpoints."""

import sqlite3
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request

from ..config import Settings
from ..credits import CreditGuard
from ..db import connect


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
