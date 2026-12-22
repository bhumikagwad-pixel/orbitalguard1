"""Grounded Gemini AI Analyst Copilot and Auth inspection routes."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from orbitalguard_api.auth import (
    AuthenticatedUser,
    ensure_resource_access,
    get_optional_user,
)
from orbitalguard_api.db.models import AnalysisRun, ConjunctionEvent
from orbitalguard_api.db.session import get_db
from orbitalguard_api.schemas import APIBaseModel
from orbitalguard_api.services.copilot_service import (
    answer_event_question,
    generate_run_brief,
)

router = APIRouter(prefix="/api/v1", tags=["copilot"])


class RunBriefResponse(APIBaseModel):
    run_id: str
    model: str
    brief: str


class EventAskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=600)


class EventAskResponse(APIBaseModel):
    event_id: str
    model: str
    question: str
    answer: str


class AuthStatusResponse(APIBaseModel):
    authenticated: bool
    user_id: str | None = None
    email: str | None = None


@router.get("/auth/me", response_model=AuthStatusResponse)
def auth_me(
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
) -> AuthStatusResponse:
    if user is None:
        return AuthStatusResponse(authenticated=False)
    return AuthStatusResponse(
        authenticated=True,
        user_id=str(user.user_id),
        email=user.email,
    )


@router.post("/runs/{run_id}/brief", response_model=RunBriefResponse)
def create_run_brief(
    run_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
) -> RunBriefResponse:
    run = db.get(AnalysisRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    ensure_resource_access(run.owner_id, user, f"Run {run_id} not found")
    try:
        res = generate_run_brief(db, run_id)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    return RunBriefResponse(**res)


@router.post("/events/{event_id}/ask", response_model=EventAskResponse)
def ask_event_copilot(
    event_id: uuid.UUID,
    payload: EventAskRequest,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
) -> EventAskResponse:
    ev = db.get(ConjunctionEvent, event_id)
    if ev is None:
        raise HTTPException(status_code=404, detail=f"Event {event_id} not found")
    ensure_resource_access(ev.run.owner_id, user, f"Event {event_id} not found")
    try:
        res = answer_event_question(db, event_id, payload.question)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    return EventAskResponse(**res)
