"""Health and spending."""

import os

from fastapi import APIRouter, Depends, Request

from .deps import Guard, local_only

router = APIRouter(prefix="/api", dependencies=[Depends(local_only)])


@router.get("/health")
def health(request: Request) -> dict[str, bool | str | int]:
    """Says which settings are present, never their values.

    The host asks every few seconds without a cookie, so this must not make a visitor.
    """
    config = request.app.state.settings
    if request.app.state.visitors:
        request.app.state.visitors.tidy()
    return {
        "ok": True,
        # The host sets it, so that a tester knows which version answers.
        "commit": os.environ.get("RENDER_GIT_COMMIT", "")[:7],
        "sarvam_key_set": config.sarvam_api_key is not None,
        "voice_agent_set": None
        not in (config.sarvam_org_id, config.sarvam_workspace_id, config.sarvam_app_id),
        "can_search": bool(config.tavily_api_key or config.exa_api_key),
        "search_refused": getattr(request.app.state.search, "refused", None) or 0,
        "can_call": config.real_calls_enabled and not config.public_demo,
        "public_demo": config.public_demo,
        "live_voice_enabled": config.live_voice_enabled,
    }


@router.get("/credits")
def credits(credit_guard: Guard) -> dict[str, int]:
    return {
        "spent_today_paise": credit_guard.spent_today_paise(),
        "budget_paise": credit_guard.budget_paise,
        "spent_total_paise": credit_guard.spent_total_paise(),
        "total_budget_paise": credit_guard.total_budget_paise,
    }
