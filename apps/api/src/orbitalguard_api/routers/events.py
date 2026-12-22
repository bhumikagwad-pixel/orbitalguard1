"""Event detail and 3D encounter geometry routes."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from orbitalguard_api.auth import (
    AuthenticatedUser,
    ensure_resource_access,
    get_optional_user,
)
from orbitalguard_api.db.models import BenchmarkResult, ConjunctionEvent
from orbitalguard_api.db.session import get_db
from orbitalguard_api.schemas import (
    ConjunctionEventDetailOut,
    ConjunctionEventSummaryOut,
    EventGeometryOut,
    GeodeticPointOut,
)
from orbitalguard_core.pipeline import compute_encounter_geometry
from orbitalguard_core.schemas import OrbitalElementRecord

router = APIRouter(prefix="/api/v1/events", tags=["events"])


@router.get("/{event_id}", response_model=ConjunctionEventDetailOut)
def get_event_detail(
    event_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
) -> ConjunctionEventDetailOut:
    ev = db.scalar(
        select(ConjunctionEvent)
        .options(
            joinedload(ConjunctionEvent.run),
            joinedload(ConjunctionEvent.object_a),
            joinedload(ConjunctionEvent.object_b),
            joinedload(ConjunctionEvent.element_a),
            joinedload(ConjunctionEvent.element_b),
            joinedload(ConjunctionEvent.assessment),
        )
        .where(ConjunctionEvent.id == event_id)
    )
    if ev is None or ev.assessment is None:
        raise HTTPException(status_code=404, detail=f"ConjunctionEvent {event_id} not found")
    ensure_resource_access(ev.run.owner_id, user, f"ConjunctionEvent {event_id} not found")

    benches = db.scalars(
        select(BenchmarkResult).where(BenchmarkResult.run_id == ev.run_id)
    ).all()
    baseline_ranks: dict[str, int] = {}
    for b in benches:
        if ev.event_key in (b.rank_map_json or {}):
            baseline_ranks[b.baseline_name] = int(b.rank_map_json[ev.event_key])

    ass = ev.assessment
    summary = ConjunctionEventSummaryOut(
        id=ev.id,
        run_id=ev.run_id,
        event_key=ev.event_key,
        object_a_norad_id=ev.object_a.norad_id,
        object_b_norad_id=ev.object_b.norad_id,
        object_a_name=ev.object_a.name,
        object_b_name=ev.object_b.name,
        object_a_type=ev.object_a.object_type,
        object_b_type=ev.object_b.object_type,
        tca_utc=ev.tca_utc,
        miss_distance_km=ev.miss_distance_km,
        relative_velocity_km_s=ev.relative_velocity_km_s,
        ric_miss_json=ev.ric_miss_json,
        uncertainty_mode=ass.uncertainty_mode,
        formal_pc=ass.formal_pc,
        proxy_uncertainty_index=ass.proxy_uncertainty_index,
        max_element_age_hours=ass.max_element_age_hours,
        propagation_horizon_hours=ass.propagation_horizon_hours,
        quality_flags=ass.quality_flags,
        priority_score=ass.priority_score,
        priority_rank=ass.priority_rank,
        explanation_text=ass.explanation_text,
        baseline_ranks=baseline_ranks,
    )
    return ConjunctionEventDetailOut(
        event=summary,
        element_a_epoch_utc=ev.element_a.epoch_utc,
        element_b_epoch_utc=ev.element_b.epoch_utc,
        element_age_hours_a=ass.element_age_hours_a,
        element_age_hours_b=ass.element_age_hours_b,
        caveat=ass.caveat,
        factor_breakdown=ass.factor_breakdown,
        state_json=ev.state_json,
        baseline_ranks=baseline_ranks,
    )


@router.get("/{event_id}/geometry", response_model=EventGeometryOut)
def get_event_geometry(
    event_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
) -> EventGeometryOut:
    ev = db.scalar(
        select(ConjunctionEvent)
        .options(
            joinedload(ConjunctionEvent.run),
            joinedload(ConjunctionEvent.element_a),
            joinedload(ConjunctionEvent.element_b),
        )
        .where(ConjunctionEvent.id == event_id)
    )
    if ev is None:
        raise HTTPException(status_code=404, detail=f"ConjunctionEvent {event_id} not found")
    ensure_resource_access(ev.run.owner_id, user, f"ConjunctionEvent {event_id} not found")

    rec_a = OrbitalElementRecord.model_validate(ev.element_a.normalized_record)
    rec_b = OrbitalElementRecord.model_validate(ev.element_b.normalized_record)
    geom = compute_encounter_geometry(rec_a, rec_b, ev.tca_utc)

    return EventGeometryOut(
        event_id=ev.id,
        tca_utc=geom.tca_utc,
        object_a_norad_id=geom.object_a_norad_id,
        object_b_norad_id=geom.object_b_norad_id,
        tca_position_a_km=geom.tca_position_a_km,
        tca_position_b_km=geom.tca_position_b_km,
        tca_geodetic=GeodeticPointOut(**geom.tca_geodetic.model_dump()),
        gmst_rad_at_tca=geom.gmst_rad_at_tca,
        surface_nadir_a_km=geom.surface_nadir_a_km,
        separation_series=[s.model_dump() for s in geom.separation_series],
        window_gmst_rad=geom.window_gmst_rad,
        window_geodetic_a=[GeodeticPointOut(**g.model_dump()) for g in geom.window_geodetic_a],
        window_trajectory_a_km=geom.window_trajectory_a_km,
        window_trajectory_b_km=geom.window_trajectory_b_km,
        orbit_path_a_km=geom.orbit_path_a_km,
        orbit_path_b_km=geom.orbit_path_b_km,
    )
