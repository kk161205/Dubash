"""Shared pieces for the endpoints."""

import re
import secrets
import sqlite3
from collections.abc import Iterator
from typing import TYPE_CHECKING, Annotated, Any
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request, Response

from ..config import Settings
from ..credits import CreditGuard
from ..db import connect

if TYPE_CHECKING:
    from ..conversations.manager import ConversationManager
    from ..visitors import Visitor

COOKIE = "dubash_visitor"
LOCAL_NAMES = {"localhost", "127.0.0.1", "::1"}


def local_only(request: Request) -> None:
    """The web app's endpoints answer this computer only.

    Sarvam reaches `/tools` through a public address, and nobody may use that address
    to approve deals or spend credits. Other websites may not do so either.
    The public demo has no `/tools`, and there each visitor sees only their own data.
    """
    origin = request.headers.get("origin")
    if request.app.state.settings.public_demo:
        if origin and urlsplit(origin).hostname != request.url.hostname:
            raise HTTPException(403, "Open Dubash on its own website.")
        return
    if request.url.hostname not in LOCAL_NAMES or (
        origin and urlsplit(origin).hostname not in LOCAL_NAMES
    ):
        raise HTTPException(403, "Open Dubash on the computer that runs it.")


def visitor_name(request: Request, response: Response) -> str:
    """A random name in a cookie. It opens this visitor's own data and nothing else."""
    if not request.app.state.visitors:
        return ""
    name = request.cookies.get(COOKIE, "")
    if not re.fullmatch(r"[\w-]{32}", name, re.ASCII):
        name = secrets.token_urlsafe(24)
        response.set_cookie(
            COOKIE, name, max_age=7 * 24 * 60 * 60, httponly=True, secure=True, samesite="lax"
        )
    return name


def visitor(request: Request, name: Annotated[str, Depends(visitor_name)]) -> "Visitor | None":
    """Only the public demo has visitors."""
    visitors = request.app.state.visitors
    return visitors.get(name) if visitors else None


Guest = Annotated[Any, Depends(visitor)]


def settings(request: Request, guest: Guest) -> Settings:
    return guest.settings if guest else request.app.state.settings


def manager(request: Request, guest: Guest) -> "ConversationManager":
    return guest.manager if guest else request.app.state.manager


def assistant(request: Request, name: Annotated[str, Depends(visitor_name)], guest: Guest) -> Any:
    """One for this computer, and on the website one for each visitor."""
    state = request.app.state
    if state.llm is None or state.speech is None:
        raise HTTPException(409, "Set SARVAM_API_KEY in .env, then restart the server.")
    if not guest:
        return state.assistant
    address = request.client.host if request.client else ""
    guest.assistant.count = lambda what: state.visitors.count(what, name, address)
    return guest.assistant


def share_of(what: str) -> Any:
    """Count this step towards the visitor's daily share, if there are visitors."""

    def count(request: Request, name: Annotated[str, Depends(visitor_name)]) -> None:
        if visitors := request.app.state.visitors:
            visitors.count(what, name, request.client.host if request.client else "")

    return Depends(count)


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
