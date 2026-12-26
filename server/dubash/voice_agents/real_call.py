"""One phone call to a real person, through Sarvam Voice Agents.

It is locked in four ways: a setting, the user's approval of this one number, shop hours, and
the budget. Each approval places one call, and a failed call is never tried again by itself.
"""

import json
import logging
import re
import sqlite3
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from ..api.tools import conversation_token
from ..clock import INDIA, now, to_text
from ..config import Settings
from ..conversations.store import Turn, language_of, outcome_of, save_conversation
from ..credits import CreditGuard, NotConnected, phone_call_paise
from ..db import connect, transaction
from ..desk.brief import build_brief
from ..desk.follow_ups import keep_promise
from ..memory import remember

logger = logging.getLogger(__name__)

SARVAM = "https://apps.sarvam.ai/api"
WAIT_SECONDS = 30
# Ringing, and the time until Sarvam reports the end.
EXTRA_SECONDS = 150
OPENS, CLOSES = 10, 19
INDIAN_NUMBER = re.compile(r"\+91[1-9]\d{9}")

# Sends a request and returns the body of the answer.
Send = Callable[[str, str, dict[str, Any] | None], bytes]


class CallRefused(Exception):
    """No call was placed. The text is shown to the user."""


@dataclass(frozen=True)
class CallResult:
    status: str
    seconds: int | None
    # False if the call was held, but its words could not be read afterwards.
    has_words: bool


def call_token(settings: Settings, conversation_id: str) -> str:
    """Different from the token for the tools, so neither opens the other."""
    return conversation_token(settings, f"call:{conversation_id}")


def approve_call(db: sqlite3.Connection, conversation_id: str, phone: str) -> None:
    """Call only after the user has said yes to calling exactly this number."""
    if not INDIAN_NUMBER.fullmatch(phone):
        raise CallRefused("Write the number as +91 and ten digits.")
    with transaction(db):
        since = to_text(now() - timedelta(hours=20))
        if db.execute(
            "SELECT 1 FROM phone_calls WHERE phone = ? AND placed_at > ?", (phone, since)
        ).fetchone():
            raise CallRefused("This number was already called today. Nobody is called twice.")
        db.execute(
            "INSERT INTO phone_calls (conversation_id, phone, approved_at) VALUES (?, ?, ?)",
            (conversation_id, phone, to_text(now())),
        )


def _send(settings: Settings) -> Send:
    def send(method: str, path: str, body: dict[str, Any] | None = None) -> bytes:
        key = settings.voice_agents_key
        request = urllib.request.Request(  # noqa: S310
            f"{SARVAM}{path}",
            json.dumps(body).encode() if body is not None else None,
            {"Content-Type": "application/json", "X-API-Key": key.get_secret_value()},
            method=method,
        )
        with urllib.request.urlopen(request, timeout=WAIT_SECONDS) as reply:  # noqa: S310
            return reply.read()

    return send


class RealCall:
    def __init__(
        self,
        settings: Settings,
        guard: CreditGuard,
        conversation_id: str,
        *,
        send: Send | None = None,
        sleep: Callable[[float], None] = time.sleep,
        moment: Callable[[], datetime] = now,
    ) -> None:
        self._settings = settings
        self._guard = guard
        self._id = conversation_id
        self._send = send or _send(settings)
        self._sleep = sleep
        self._moment = moment

    def run(self) -> CallResult:
        """Place the call, wait until it ends, and save what was said."""
        self._check_allowed()
        limit = self._settings.max_conversation_seconds
        db = connect(self._settings.database_path)
        try:
            body = self._request(db)
            with self._guard.paid_request(
                "voice_agents", phone_call_paise(limit), f"a call, up to {limit} seconds", self._id
            ) as charge:
                self._place(db, body)
                ended = self._wait(db, limit + EXTRA_SECONDS)
                if ended is None:
                    # It may have been held, so the reserved cost stays.
                    self._close(db)
                    return CallResult("unknown", None, False)
                if ended["status"] != "connected":
                    charge.settle(0, f"not answered: {ended['status']}")
                    self._close(db)
                    return CallResult(ended["status"], ended["seconds"], False)
                if ended["seconds"] is not None:
                    seconds = max(1, ended["seconds"])
                    charge.settle(phone_call_paise(seconds), f"a call, {seconds} seconds")
            has_words = self._save(ended["interaction_id"])
            remember(db, self._id)
            with transaction(db):
                keep_promise(db, self._id)
            return CallResult("connected", ended["seconds"], has_words)
        finally:
            db.close()

    def _check_allowed(self) -> None:
        settings = self._settings
        if settings.public_demo or not settings.real_calls_enabled:
            raise CallRefused("Real calls are off. Set REAL_CALLS_ENABLED=true to allow them.")
        needed = {
            "SARVAM_ORG_ID": settings.sarvam_org_id,
            "SARVAM_WORKSPACE_ID": settings.sarvam_workspace_id,
            "SARVAM_APP_ID": settings.sarvam_app_id,
            "SARVAM_APP_VERSION": settings.sarvam_app_version,
            "SARVAM_PHONE_CONNECTION_ID": settings.sarvam_phone_connection_id,
            "SARVAM_PHONE_NUMBER": settings.sarvam_phone_number,
            "PUBLIC_BASE_URL": settings.public_base_url,
            "TOOL_SHARED_SECRET": settings.tool_shared_secret,
            "SARVAM_VOICE_AGENTS_API_KEY": settings.voice_agents_key,
        }
        missing = [name for name, value in needed.items() if value is None]
        if missing:
            raise CallRefused(f"Set these in .env first: {', '.join(missing)}")
        if not OPENS <= self._moment().astimezone(INDIA).hour < CLOSES:
            raise CallRefused(f"Shops are called only from {OPENS}:00 to {CLOSES}:00.")

    @property
    def _workspace(self) -> str:
        return f"{self._settings.sarvam_org_id}/workspaces/{self._settings.sarvam_workspace_id}"

    def _request(self, db: sqlite3.Connection) -> dict[str, Any]:
        settings = self._settings
        call = db.execute(
            "SELECT phone FROM phone_calls WHERE conversation_id = ? AND placed_at IS NULL",
            (self._id,),
        ).fetchone()
        if call is None:
            raise CallRefused("This call was not approved, or its approval was already used.")
        brief = build_brief(db, self._id)
        address = f"{settings.public_base_url.rstrip('/')}/calls/{self._id}"
        return {
            "app_config": {
                "app_id": settings.sarvam_app_id,
                "app_version": settings.sarvam_app_version,
                "connection_config": {
                    "connection_id": settings.sarvam_phone_connection_id,
                    "agent_phone_number": settings.sarvam_phone_number,
                },
                "agent_variables": {
                    **{name: str(value) for name, value in brief.as_variables().items()},
                    # Only the tools use this. The model does not see it.
                    "tool_token": conversation_token(settings, self._id),
                },
                "app_overrides": {"initial_language_name": brief.start_language},
            },
            "user_config": {"user_phone_number": call["phone"]},
            "webhook_config": {"url": f"{address}/{call_token(settings, self._id)}"},
        }

    def _place(self, db: sqlite3.Connection, body: dict[str, Any]) -> None:
        # Used up before it is sent, so that no fault can call the same person twice.
        used = db.execute(
            "UPDATE phone_calls SET placed_at = ? WHERE conversation_id = ? AND placed_at IS NULL",
            (to_text(now()), self._id),
        ).rowcount
        if used != 1:
            raise NotConnected("This approval was already used.")
        try:
            reply = json.loads(
                self._send("POST", f"/outbounds/v1/orgs/{self._workspace}/outbounds", body)
            )
        except urllib.error.HTTPError as error:
            self._close(db)
            if 400 <= error.code < 500:
                raise NotConnected(f"Sarvam did not place the call: {error.code}.") from None
            raise ConnectionError(f"Sarvam answered {error.code}. It may have called.") from None
        except (OSError, ValueError) as error:
            self._close(db)
            raise ConnectionError(
                f"No clear answer from Sarvam ({type(error).__name__}). It may have called."
            ) from None
        attempt = reply.get("attempt_id") if isinstance(reply, dict) else None
        db.execute(
            "UPDATE phone_calls SET attempt_id = ? WHERE conversation_id = ?", (attempt, self._id)
        )

    def _wait(self, db: sqlite3.Connection, seconds: int) -> sqlite3.Row | None:
        """The server gets Sarvam's message and writes it down. This only looks for it."""
        for _ in range(seconds):
            row = db.execute(
                "SELECT * FROM phone_calls WHERE conversation_id = ? AND status IS NOT NULL",
                (self._id,),
            ).fetchone()
            if row:
                return row
            self._sleep(1)
        return None

    def _close(self, db: sqlite3.Connection) -> None:
        db.execute(
            "UPDATE conversations SET state = 'interrupted', ended_at = ?"
            " WHERE id = ? AND state = 'live'",
            (to_text(now()), self._id),
        )

    def _save(self, interaction: str | None) -> bool:
        """The words and the recording come from Sarvam a little after the call."""
        refused = outcome_of(self._settings, self._id) == "recording_refused"
        turns: list[Turn] = []
        recording = None
        if interaction and not refused:
            turns = self._later(lambda: self._turns(interaction)) or []
            if sound := self._later(lambda: self._fetch("recordings", interaction)):
                recording = self._settings.data_path / "recordings" / f"{self._id}.wav"
                recording.parent.mkdir(parents=True, exist_ok=True)
                recording.write_bytes(sound)
        save_conversation(
            self._settings,
            self._id,
            turns,
            ended_well=True,
            interaction_id=interaction,
            recording=recording,
        )
        return bool(turns)

    def _later(self, fetch: Callable[[], Any]) -> Any:
        for wait in (3, 7, 20):
            self._sleep(wait)
            try:
                if found := fetch():
                    return found
            except (OSError, ValueError, KeyError, TypeError) as error:
                logger.info("Not there yet: %s", type(error).__name__)
        return None

    def _fetch(self, what: str, interaction: str) -> bytes:
        settings = self._settings
        return self._send(
            "GET",
            f"/analytics/v1/{settings.sarvam_org_id}/{settings.sarvam_workspace_id}"
            f"/{settings.sarvam_app_id}/{what}/{interaction}",
            None,
        )

    def _turns(self, interaction: str) -> list[Turn]:
        """Sarvam gives no times, so a price cannot be played from this recording by itself."""
        turns = []
        for message in json.loads(self._fetch("transcripts", interaction))["messages"]:
            words = str(message.get("content") or "").strip()
            role = str(message.get("role")).lower()
            if not words or role in ("system", "tool"):
                continue
            speaker = "supplier" if role in ("user", "customer", "caller") else "dubash"
            turns.append(Turn(speaker, words, words, None, None, language_of(words)))
        return turns
