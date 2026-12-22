"""Catalog ingestion, snapshots, and orbital object explorer routes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.orm import Session

from orbitalguard_api.auth import AuthenticatedUser, get_optional_user
from orbitalguard_api.config import get_settings
from orbitalguard_api.db.models import DataSource, OrbitalElementSet, OrbitalObject
from orbitalguard_api.db.session import get_db
from orbitalguard_api.schemas import (
    CelestrakIngestRequest,
    CelestrakIngestResponse,
    DataSourceListResponse,
    DataSourceOut,
    OrbitalObjectListResponse,
    OrbitalObjectOut,
)
from orbitalguard_api.services.catalog_service import (
    build_data_source_out,
    persist_ingestion_result,
)
from orbitalguard_api.workers.celery_app import celery_app
from orbitalguard_api.workers.tasks import ingest_celestrak_task
from orbitalguard_core.constants import DEFAULT_STALE_THRESHOLD_HOURS
from orbitalguard_core.ingestion import parse_auto, parse_cdm_covariances
from orbitalguard_core.schemas import SourceFormat

router = APIRouter(prefix="/api/v1/catalog", tags=["catalog"])


@router.post(
    "/ingest/celestrak",
    response_model=CelestrakIngestResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def ingest_celestrak(
    payload: CelestrakIngestRequest,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
) -> CelestrakIngestResponse:
    """Trigger async CelesTrak OMM GP ingestion."""
    source = DataSource(
        source_type="celestrak_omm",
        source_name=f"celestrak:{payload.group}",
        format=SourceFormat.OMM_JSON.value,
        sha256_hash="pending",
        retrieved_at=datetime.now(UTC),
        accepted_count=0,
        rejected_count=0,
        rejection_report=[],
        status="QUEUED",
        owner_id=user.user_id if user else None,
    )
    db.add(source)
    db.commit()
    db.refresh(source)

    if get_settings().celery_task_always_eager:
        celery_app.conf.task_always_eager = True
    async_res = ingest_celestrak_task.delay(str(source.id), payload.group, payload.limit)
    return CelestrakIngestResponse(
        job_id=str(async_res.id),
        source_id=source.id,
        status=source.status,
    )


@router.post(
    "/ingest/upload",
    response_model=DataSourceOut,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_upload(
    file: Annotated[UploadFile, File(...)],
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
    covariance_file: Annotated[UploadFile | None, File()] = None,
    source_name: Annotated[str | None, Form()] = None,
) -> DataSourceOut:
    """Ingest uploaded TLE or OMM (JSON/CSV/XML) catalog plus optional CDM covariance JSON."""
    max_bytes = get_settings().max_upload_bytes
    raw_bytes = await file.read(max_bytes + 1)
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded catalog file is empty")
    if len(raw_bytes) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"Uploaded catalog exceeds maximum size ({max_bytes} bytes)",
        )

    resolved_name = source_name or file.filename or "uploaded_catalog"
    result = parse_auto(raw_bytes, source_name=resolved_name)

    covariances = None
    if covariance_file is not None:
        cov_bytes = await covariance_file.read(max_bytes + 1)
        if len(cov_bytes) > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"Uploaded covariance file exceeds maximum size ({max_bytes} bytes)",
            )
        if cov_bytes:
            covs, cov_rejections = parse_cdm_covariances(cov_bytes)
            covariances = covs
            if cov_rejections:
                result.rejection_report.extend(cov_rejections)
                result.rejected_count += len(cov_rejections)

    source = persist_ingestion_result(
        db=db,
        result=result,
        source_type="local_upload",
        covariances=covariances,
        owner_id=user.user_id if user else None,
    )
    return build_data_source_out(db, source)


@router.get("/sources", response_model=DataSourceListResponse)
def list_sources(
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DataSourceListResponse:
    stmt = select(DataSource)
    if user is not None:
        stmt = stmt.where(
            or_(DataSource.owner_id == user.user_id, DataSource.owner_id.is_(None))
        )
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(
        stmt.order_by(DataSource.retrieved_at.desc()).offset(offset).limit(limit)
    ).all()
    items = [build_data_source_out(db, row) for row in rows]
    return DataSourceListResponse(items=items, total=total)


@router.get("/objects", response_model=OrbitalObjectListResponse)
def list_objects(
    db: Annotated[Session, Depends(get_db)],
    search: Annotated[str | None, Query()] = None,
    object_type: Annotated[str | None, Query()] = None,
    source_id: Annotated[uuid.UUID | None, Query()] = None,
    stale_only: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OrbitalObjectListResponse:
    stale_cutoff = datetime.now(UTC) - timedelta(hours=DEFAULT_STALE_THRESHOLD_HOURS)

    elem_sub = (
        select(
            OrbitalElementSet.object_id,
            func.max(OrbitalElementSet.epoch_utc).label("max_epoch"),
        )
        .group_by(OrbitalElementSet.object_id)
    )
    if source_id is not None:
        elem_sub = elem_sub.where(OrbitalElementSet.source_id == source_id)
    subq = elem_sub.subquery()

    stmt = (
        select(OrbitalObject, OrbitalElementSet)
        .join(subq, OrbitalObject.id == subq.c.object_id)
        .join(
            OrbitalElementSet,
            (OrbitalElementSet.object_id == subq.c.object_id)
            & (OrbitalElementSet.epoch_utc == subq.c.max_epoch),
        )
    )
    if source_id is not None:
        stmt = stmt.where(OrbitalElementSet.source_id == source_id)
    if object_type:
        stmt = stmt.where(OrbitalObject.object_type == object_type.upper())
    if stale_only:
        stmt = stmt.where(OrbitalElementSet.epoch_utc < stale_cutoff)
    if search:
        pattern = f"%{search.strip()}%"
        conditions: list[ColumnElement[bool]] = [
            OrbitalObject.name.ilike(pattern),
            OrbitalObject.intl_designator.ilike(pattern),
        ]
        if search.strip().isdigit():
            conditions.append(OrbitalObject.norad_id == int(search.strip()))
        stmt = stmt.where(or_(*conditions))

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = int(db.scalar(count_stmt) or 0)

    rows = db.execute(
        stmt.order_by(OrbitalObject.norad_id.asc()).offset(offset).limit(limit)
    ).all()

    items: list[OrbitalObjectOut] = []
    seen_ids: set[uuid.UUID] = set()
    for obj, el in rows:
        if obj.id in seen_ids:
            continue
        seen_ids.add(obj.id)
        ep = el.epoch_utc.replace(tzinfo=UTC) if el.epoch_utc.tzinfo is None else el.epoch_utc
        items.append(
            OrbitalObjectOut(
                id=obj.id,
                norad_id=obj.norad_id,
                name=obj.name,
                intl_designator=obj.intl_designator,
                object_type=obj.object_type,
                country_code=obj.country_code,
                latest_epoch_utc=ep,
                apogee_km=el.apogee_km,
                perigee_km=el.perigee_km,
                inclination_deg=el.inclination_deg,
                bstar=el.bstar,
                is_stale=ep < stale_cutoff,
            )
        )
    return OrbitalObjectListResponse(items=items, total=total, limit=limit, offset=offset)
