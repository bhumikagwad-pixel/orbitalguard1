"""Watchlists CRUD endpoints."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from orbitalguard_api.auth import (
    AuthenticatedUser,
    ensure_resource_access,
    get_optional_user,
)
from orbitalguard_api.db.models import Watchlist
from orbitalguard_api.db.session import get_db
from orbitalguard_api.schemas import (
    WatchlistCreateRequest,
    WatchlistListResponse,
    WatchlistOut,
    WatchlistUpdateRequest,
)

router = APIRouter(prefix="/api/v1/watchlists", tags=["watchlists"])


def _to_out(wl: Watchlist) -> WatchlistOut:
    return WatchlistOut(
        id=wl.id,
        name=wl.name,
        description=wl.description,
        norad_ids=[int(x) for x in wl.norad_ids],
        weight_profile=dict(wl.weight_profile),
        created_at=wl.created_at,
    )


@router.get("", response_model=WatchlistListResponse)
def list_watchlists(
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
) -> WatchlistListResponse:
    stmt = select(Watchlist)
    if user is not None:
        stmt = stmt.where(or_(Watchlist.owner_id == user.user_id, Watchlist.owner_id.is_(None)))
    rows = db.scalars(stmt.order_by(Watchlist.created_at.desc())).all()
    items = [_to_out(r) for r in rows]
    return WatchlistListResponse(items=items, total=len(items))


@router.post("", response_model=WatchlistOut, status_code=status.HTTP_201_CREATED)
def create_watchlist(
    payload: WatchlistCreateRequest,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
) -> WatchlistOut:
    existing = db.scalar(select(Watchlist).where(Watchlist.name == payload.name))
    if existing is not None:
        raise HTTPException(status_code=409, detail=f"Watchlist {payload.name!r} already exists")
    wl = Watchlist(
        name=payload.name,
        description=payload.description,
        norad_ids=sorted({int(x) for x in payload.norad_ids if int(x) > 0}),
        weight_profile=payload.weight_profile.normalized().model_dump(mode="json"),
        owner_id=user.user_id if user else None,
    )
    db.add(wl)
    db.commit()
    db.refresh(wl)
    return _to_out(wl)


@router.get("/{watchlist_id}", response_model=WatchlistOut)
def get_watchlist(
    watchlist_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
) -> WatchlistOut:
    wl = db.get(Watchlist, watchlist_id)
    if wl is None:
        raise HTTPException(status_code=404, detail=f"Watchlist {watchlist_id} not found")
    ensure_resource_access(wl.owner_id, user, f"Watchlist {watchlist_id} not found")
    return _to_out(wl)


@router.patch("/{watchlist_id}", response_model=WatchlistOut)
def update_watchlist(
    watchlist_id: uuid.UUID,
    payload: WatchlistUpdateRequest,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
) -> WatchlistOut:
    wl = db.get(Watchlist, watchlist_id)
    if wl is None:
        raise HTTPException(status_code=404, detail=f"Watchlist {watchlist_id} not found")
    ensure_resource_access(wl.owner_id, user, f"Watchlist {watchlist_id} not found")
    if payload.name is not None:
        wl.name = payload.name
    if payload.description is not None:
        wl.description = payload.description
    if payload.norad_ids is not None:
        wl.norad_ids = sorted({int(x) for x in payload.norad_ids if int(x) > 0})
    if payload.weight_profile is not None:
        wl.weight_profile = payload.weight_profile.normalized().model_dump(mode="json")
    db.commit()
    db.refresh(wl)
    return _to_out(wl)


@router.delete("/{watchlist_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_watchlist(
    watchlist_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
) -> Response:
    wl = db.get(Watchlist, watchlist_id)
    if wl is None:
        raise HTTPException(status_code=404, detail=f"Watchlist {watchlist_id} not found")
    ensure_resource_access(wl.owner_id, user, f"Watchlist {watchlist_id} not found")
    db.delete(wl)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
