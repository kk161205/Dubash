"""Sarvam tells here how a real phone call ended. The public website does not have this."""

import hmac
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..voice_agents.real_call import call_token
from .deps import Config, Database

router = APIRouter(prefix="/calls")


class CallEnded(BaseModel):
    status: str = Field(max_length=40)
    duration: Any = None
    interaction_id: str | None = Field(default=None, max_length=200)


@router.post("/{conversation_id}/{token}")
def call_ended(
    conversation_id: str, token: str, body: CallEnded, db: Database, config: Config
) -> dict[str, str]:
    """Only the first message counts, and only for a call that was really placed."""
    if config.tool_shared_secret is None or not hmac.compare_digest(
        token.encode(), call_token(config, conversation_id).encode()
    ):
        raise HTTPException(401, "Not allowed.")
    try:
        seconds = max(0, int(float(body.duration)))
    except (TypeError, ValueError, OverflowError):
        seconds = None
    db.execute(
        "UPDATE phone_calls SET status = ?, seconds = ?, interaction_id = ?"
        " WHERE conversation_id = ? AND placed_at IS NOT NULL AND status IS NULL",
        (body.status.lower(), seconds, body.interaction_id, conversation_id),
    )
    return {"status": "OK"}
