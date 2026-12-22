"""Catalog ingestion persistence and freshness statistics service."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from orbitalguard_api.db.models import DataSource, OrbitalElementSet, OrbitalObject
from orbitalguard_api.metrics import INGESTIONS_TOTAL
from orbitalguard_api.schemas import DataSourceOut
from orbitalguard_core.constants import DEFAULT_STALE_THRESHOLD_HOURS
from orbitalguard_core.schemas import CovarianceRecord, IngestionResult


def persist_ingestion_result(
    db: Session,
    result: IngestionResult,
    source_type: str,
    covariances: list[CovarianceRecord] | None = None,
    existing_source_id: uuid.UUID | None = None,
    owner_id: uuid.UUID | None = None,
) -> DataSource:
    """Persist validated orbital objects, element sets, and immutable snapshot metadata."""
    cov_payload = [c.model_dump(mode="json") for c in covariances] if covariances else None

    if existing_source_id is not None:
        source = db.get(DataSource, existing_source_id)
        if source is None:
            raise ValueError(f"DataSource {existing_source_id} not found")
        source.source_type = source_type
        source.source_name = result.source_name
        source.format = result.source_format.value
        source.sha256_hash = result.sha256_hash
        source.retrieved_at = result.retrieved_at
        source.accepted_count = result.accepted_count
        source.rejected_count = result.rejected_count
        source.rejection_report = [r.model_dump(mode="json") for r in result.rejection_report]
        source.covariances_json = cov_payload
        source.status = "READY"
    else:
        source = DataSource(
            source_type=source_type,
            source_name=result.source_name,
            format=result.source_format.value,
            sha256_hash=result.sha256_hash,
            retrieved_at=result.retrieved_at,
            accepted_count=result.accepted_count,
            rejected_count=result.rejected_count,
            rejection_report=[r.model_dump(mode="json") for r in result.rejection_report],
            covariances_json=cov_payload,
            status="READY",
            owner_id=owner_id,
        )
        db.add(source)
        db.flush()

    if result.records:
        norad_ids = [rec.norad_id for rec in result.records]
        existing_objs = db.scalars(
            select(OrbitalObject).where(OrbitalObject.norad_id.in_(norad_ids))
        ).all()
        obj_by_norad = {obj.norad_id: obj for obj in existing_objs}

        for rec in result.records:
            obj = obj_by_norad.get(rec.norad_id)
            if obj is None:
                obj = OrbitalObject(
                    norad_id=rec.norad_id,
                    name=rec.object_name,
                    intl_designator=rec.intl_designator,
                    object_type=rec.object_type.value,
                    country_code=rec.country_code,
                )
                db.add(obj)
                db.flush()
                obj_by_norad[rec.norad_id] = obj
            else:
                obj.name = rec.object_name
                if rec.intl_designator:
                    obj.intl_designator = rec.intl_designator
                if rec.object_type.value != "UNKNOWN":
                    obj.object_type = rec.object_type.value
                if rec.country_code:
                    obj.country_code = rec.country_code

            db.add(
                OrbitalElementSet(
                    object_id=obj.id,
                    source_id=source.id,
                    epoch_utc=rec.epoch_utc,
                    inclination_deg=rec.inclination_deg,
                    eccentricity=rec.eccentricity,
                    mean_motion=rec.mean_motion_rev_day,
                    bstar=rec.bstar,
                    apogee_km=rec.apogee_km,
                    perigee_km=rec.perigee_km,
                    normalized_record=rec.model_dump(mode="json"),
                    raw_payload=rec.raw_payload,
                )
            )

    db.commit()
    db.refresh(source)
    INGESTIONS_TOTAL.labels(source_type=source_type, status="success").inc()
    return source


def build_data_source_out(db: Session, source: DataSource) -> DataSourceOut:
    """Enrich DataSource row with freshness summary metrics."""
    newest, oldest = db.execute(
        select(
            func.max(OrbitalElementSet.epoch_utc),
            func.min(OrbitalElementSet.epoch_utc),
        ).where(OrbitalElementSet.source_id == source.id)
    ).one()
    stale_cutoff = datetime.now(UTC) - timedelta(hours=DEFAULT_STALE_THRESHOLD_HOURS)
    stale_count = int(
        db.scalar(
            select(func.count(OrbitalElementSet.id)).where(
                OrbitalElementSet.source_id == source.id,
                OrbitalElementSet.epoch_utc < stale_cutoff,
            )
        )
        or 0
    )
    return DataSourceOut(
        id=source.id,
        source_type=source.source_type,
        source_name=source.source_name,
        format=source.format,
        sha256_hash=source.sha256_hash,
        retrieved_at=source.retrieved_at,
        accepted_count=source.accepted_count,
        rejected_count=source.rejected_count,
        rejection_report=source.rejection_report or [],
        status=source.status,
        covariance_count=len(source.covariances_json or []),
        newest_epoch_utc=newest,
        oldest_epoch_utc=oldest,
        stale_object_count=stale_count,
    )
