"""Alert rules CRUD and dashboard alert feed routes."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload

from orbitalguard_api.auth import (
    AuthenticatedUser,
    ensure_resource_access,
    get_optional_user,
)
from orbitalguard_api.db.models import AlertDelivery, AlertRule
from orbitalguard_api.db.session import get_db
from orbitalguard_api.schemas import (
    AlertDeliveryOut,
    AlertFeedResponse,
    AlertRuleCreateRequest,
    AlertRuleListResponse,
    AlertRuleOut,
    AlertRuleUpdateRequest,
)

router = APIRouter(prefix="/api/v1", tags=["alerts"])


def _rule_out(rule: AlertRule) -> AlertRuleOut:
    return AlertRuleOut(
        id=rule.id,
        name=rule.name,
        watchlist_id=rule.watchlist_id,
        min_priority_score=rule.min_priority_score,
        max_miss_distance_km=rule.max_miss_distance_km,
        trigger_on_stale=rule.trigger_on_stale,
        webhook_url=rule.webhook_url,
        is_active=rule.is_active,
        created_at=rule.created_at,
    )


@router.get("/alert-rules", response_model=AlertRuleListResponse)
def list_alert_rules(
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
) -> AlertRuleListResponse:
    stmt = select(AlertRule)
    if user is not None:
        stmt = stmt.where(or_(AlertRule.owner_id == user.user_id, AlertRule.owner_id.is_(None)))
    rows = db.scalars(stmt.order_by(AlertRule.created_at.desc())).all()
    items = [_rule_out(r) for r in rows]
    return AlertRuleListResponse(items=items, total=len(items))


@router.post("/alert-rules", response_model=AlertRuleOut, status_code=status.HTTP_201_CREATED)
def create_alert_rule(
    payload: AlertRuleCreateRequest,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
) -> AlertRuleOut:
    rule = AlertRule(
        name=payload.name,
        watchlist_id=payload.watchlist_id,
        min_priority_score=payload.min_priority_score,
        max_miss_distance_km=payload.max_miss_distance_km,
        trigger_on_stale=payload.trigger_on_stale,
        webhook_url=payload.webhook_url,
        is_active=payload.is_active,
        owner_id=user.user_id if user else None,
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return _rule_out(rule)


@router.patch("/alert-rules/{rule_id}", response_model=AlertRuleOut)
def update_alert_rule(
    rule_id: uuid.UUID,
    payload: AlertRuleUpdateRequest,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
) -> AlertRuleOut:
    rule = db.get(AlertRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail=f"AlertRule {rule_id} not found")
    ensure_resource_access(rule.owner_id, user, f"AlertRule {rule_id} not found")
    for field, val in payload.model_dump(exclude_unset=True).items():
        setattr(rule, field, val)
    db.commit()
    db.refresh(rule)
    return _rule_out(rule)


@router.delete("/alert-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_alert_rule(
    rule_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
) -> Response:
    rule = db.get(AlertRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail=f"AlertRule {rule_id} not found")
    ensure_resource_access(rule.owner_id, user, f"AlertRule {rule_id} not found")
    db.delete(rule)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/alerts", response_model=AlertFeedResponse)
def list_alerts(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AlertFeedResponse:
    rows = db.scalars(
        select(AlertDelivery)
        .options(joinedload(AlertDelivery.rule))
        .order_by(AlertDelivery.triggered_at.desc())
        .limit(limit)
    ).all()
    items = [
        AlertDeliveryOut(
            id=d.id,
            rule_id=d.rule_id,
            rule_name=d.rule.name if d.rule else "Rule",
            event_id=d.event_id,
            status=d.status,
            http_status=d.http_status,
            triggered_at=d.triggered_at,
            payload_json=d.payload_json,
        )
        for d in rows
    ]
    return AlertFeedResponse(items=items, total=len(items))
