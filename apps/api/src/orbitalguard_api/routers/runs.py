"""Screening runs, deterministic replay, SSE streaming, benchmarks, and exports."""

from __future__ import annotations

import csv
import io
import json
import uuid
from collections.abc import Iterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased, joinedload

from orbitalguard_api.auth import (
    AuthenticatedUser,
    ensure_resource_access,
    get_optional_user,
)
from orbitalguard_api.config import get_settings
from orbitalguard_api.db.models import (
    AnalysisRun,
    BenchmarkResult,
    ConjunctionEvent,
    EventAssessment,
    OrbitalObject,
)
from orbitalguard_api.db.session import get_db, get_session_factory
from orbitalguard_api.schemas import (
    BenchmarkOut,
    ConjunctionEventListResponse,
    ConjunctionEventSummaryOut,
    CreateRunRequest,
    ReplayRunRequest,
    RunBenchmarksResponse,
    RunListResponse,
    RunOut,
    RunQueuedResponse,
)
from orbitalguard_api.services.pubsub import stream_run_progress
from orbitalguard_api.services.run_service import (
    build_run_out,
    create_queued_run,
    create_replay_run,
)
from orbitalguard_api.workers.celery_app import celery_app
from orbitalguard_api.workers.tasks import execute_run_task
from orbitalguard_core.constants import ADVISORY_NOTICE

router = APIRouter(prefix="/api/v1/runs", tags=["runs"])


def _dispatch_run_task(run_id: uuid.UUID) -> None:
    if get_settings().celery_task_always_eager:
        celery_app.conf.task_always_eager = True
    execute_run_task.delay(str(run_id))


@router.post("", response_model=RunQueuedResponse, status_code=status.HTTP_202_ACCEPTED)
def create_run(
    payload: CreateRunRequest,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
) -> RunQueuedResponse:
    try:
        run = create_queued_run(db, payload, owner_id=user.user_id if user else None)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    _dispatch_run_task(run.id)
    db.refresh(run)
    return RunQueuedResponse(run_id=run.id, status=run.status, stage=run.stage)


@router.post(
    "/{run_id}/replay",
    response_model=RunQueuedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def replay_run(
    run_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
    payload: ReplayRunRequest | None = None,
) -> RunQueuedResponse:
    try:
        replay = create_replay_run(
            db,
            original_run_id=run_id,
            override_weights=payload.weights if payload else None,
            owner_id=user.user_id if user else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    _dispatch_run_task(replay.id)
    db.refresh(replay)
    return RunQueuedResponse(run_id=replay.id, status=replay.status, stage=replay.stage)


@router.get("", response_model=RunListResponse)
def list_runs(
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RunListResponse:
    stmt = select(AnalysisRun).options(joinedload(AnalysisRun.source))
    if user is not None:
        stmt = stmt.where(
            or_(AnalysisRun.owner_id == user.user_id, AnalysisRun.owner_id.is_(None))
        )
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(
        stmt.order_by(AnalysisRun.created_at.desc()).offset(offset).limit(limit)
    ).all()
    items = [build_run_out(db, r) for r in rows]
    return RunListResponse(items=items, total=total)


@router.get("/{run_id}", response_model=RunOut)
def get_run(
    run_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
) -> RunOut:
    run = db.scalar(
        select(AnalysisRun)
        .options(joinedload(AnalysisRun.source))
        .where(AnalysisRun.id == run_id)
    )
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    ensure_resource_access(run.owner_id, user, f"Run {run_id} not found")
    return build_run_out(db, run)


@router.get("/{run_id}/stream")
async def stream_run(run_id: uuid.UUID) -> StreamingResponse:
    """Server-Sent Events stream of live pipeline stage transitions."""
    factory = get_session_factory()
    return StreamingResponse(
        stream_run_progress(run_id, factory),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _baseline_rank_lookup(
    db: Session,
    run_id: uuid.UUID,
) -> dict[str, dict[str, int]]:
    benches = db.scalars(
        select(BenchmarkResult).where(BenchmarkResult.run_id == run_id)
    ).all()
    by_event: dict[str, dict[str, int]] = {}
    for b in benches:
        for ev_key, rank in (b.rank_map_json or {}).items():
            by_event.setdefault(ev_key, {})[b.baseline_name] = int(rank)
    return by_event


@router.get("/{run_id}/events", response_model=ConjunctionEventListResponse)
def list_run_events(
    run_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
    min_priority: Annotated[float | None, Query(ge=0.0, le=100.0)] = None,
    max_miss_km: Annotated[float | None, Query(gt=0.0)] = None,
    uncertainty_mode: Annotated[str | None, Query()] = None,
    norad_id: Annotated[int | None, Query(gt=0)] = None,
    stale_only: Annotated[bool, Query()] = False,
    sort_by: Annotated[str, Query()] = "priority_rank",
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ConjunctionEventListResponse:
    run = db.get(AnalysisRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    ensure_resource_access(run.owner_id, user, f"Run {run_id} not found")

    obj_a = aliased(OrbitalObject)
    obj_b = aliased(OrbitalObject)

    stmt = (
        select(ConjunctionEvent, EventAssessment, obj_a, obj_b)
        .join(EventAssessment, EventAssessment.event_id == ConjunctionEvent.id)
        .join(obj_a, obj_a.id == ConjunctionEvent.object_a_id)
        .join(obj_b, obj_b.id == ConjunctionEvent.object_b_id)
        .where(ConjunctionEvent.run_id == run_id)
    )
    if min_priority is not None:
        stmt = stmt.where(EventAssessment.priority_score >= min_priority)
    if max_miss_km is not None:
        stmt = stmt.where(ConjunctionEvent.miss_distance_km <= max_miss_km)
    if uncertainty_mode:
        stmt = stmt.where(EventAssessment.uncertainty_mode == uncertainty_mode.upper())
    if norad_id is not None:
        stmt = stmt.where((obj_a.norad_id == norad_id) | (obj_b.norad_id == norad_id))

    if stale_only:
        rows_all = db.execute(stmt).all()
        filtered_rows = [
            row for row in rows_all if bool(row[1].quality_flags.get("stale_data_flag"))
        ]
        total = len(filtered_rows)
        if sort_by == "miss_distance":
            filtered_rows.sort(key=lambda r: (r[0].miss_distance_km, r[1].priority_rank))
        elif sort_by == "tca_utc":
            filtered_rows.sort(key=lambda r: (r[0].tca_utc, r[1].priority_rank))
        elif sort_by == "priority_score":
            filtered_rows.sort(key=lambda r: (-r[1].priority_score, r[1].priority_rank))
        else:
            filtered_rows.sort(key=lambda r: r[1].priority_rank)
        rows = filtered_rows[offset : offset + limit]
    else:
        total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        order_map: dict[str, Any] = {
            "miss_distance": ConjunctionEvent.miss_distance_km.asc(),
            "tca_utc": ConjunctionEvent.tca_utc.asc(),
            "priority_score": EventAssessment.priority_score.desc(),
        }
        order_col = order_map.get(sort_by, EventAssessment.priority_rank.asc())
        rows = list(db.execute(stmt.order_by(order_col).offset(offset).limit(limit)).all())

    rank_lookup = _baseline_rank_lookup(db, run_id)
    items = [
        ConjunctionEventSummaryOut(
            id=ev.id,
            run_id=ev.run_id,
            event_key=ev.event_key,
            object_a_norad_id=oa.norad_id,
            object_b_norad_id=ob.norad_id,
            object_a_name=oa.name,
            object_b_name=ob.name,
            object_a_type=oa.object_type,
            object_b_type=ob.object_type,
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
            baseline_ranks=rank_lookup.get(ev.event_key, {}),
        )
        for ev, ass, oa, ob in rows
    ]
    return ConjunctionEventListResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/{run_id}/benchmarks", response_model=RunBenchmarksResponse)
def get_run_benchmarks(
    run_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
) -> RunBenchmarksResponse:
    run = db.get(AnalysisRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    ensure_resource_access(run.owner_id, user, f"Run {run_id} not found")

    benches = db.scalars(
        select(BenchmarkResult).where(BenchmarkResult.run_id == run_id)
    ).all()
    bench_out = [
        BenchmarkOut(
            baseline_name=b.baseline_name,
            spearman_vs_proposed=b.metrics_json.get("spearman_vs_proposed"),
            spearman_p_value=b.metrics_json.get("spearman_p_value"),
            top_k_overlap=b.metrics_json.get("top_k_overlap", {}),
            top_k_stale_promoted=b.metrics_json.get("top_k_stale_promoted", {}),
            top_k_high_uncertainty_promoted=b.metrics_json.get(
                "top_k_high_uncertainty_promoted", {}
            ),
            rank_map=b.rank_map_json or {},
        )
        for b in benches
    ]

    rank_lookup = _baseline_rank_lookup(db, run_id)
    ev_rows = db.scalars(
        select(ConjunctionEvent)
        .options(
            joinedload(ConjunctionEvent.object_a),
            joinedload(ConjunctionEvent.object_b),
            joinedload(ConjunctionEvent.assessment),
        )
        .where(ConjunctionEvent.run_id == run_id)
    ).all()
    rank_shifts: list[dict[str, Any]] = []
    for ev in ev_rows:
        if ev.assessment is None:
            continue
        ranks = rank_lookup.get(ev.event_key, {})
        dist_rank = ranks.get("distance_only", ev.assessment.priority_rank)
        rule_rank = ranks.get("rule_based", ev.assessment.priority_rank)
        prop_rank = ranks.get("orbitalguard_proposed", ev.assessment.priority_rank)
        rank_shifts.append(
            {
                "event_id": str(ev.id),
                "event_key": ev.event_key,
                "pair": f"{ev.object_a.name} ({ev.object_a.norad_id}) vs "
                f"{ev.object_b.name} ({ev.object_b.norad_id})",
                "miss_distance_km": ev.miss_distance_km,
                "priority_score": ev.assessment.priority_score,
                "uncertainty_mode": ev.assessment.uncertainty_mode,
                "stale_data_flag": bool(ev.assessment.quality_flags.get("stale_data_flag")),
                "distance_only_rank": dist_rank,
                "rule_based_rank": rule_rank,
                "proposed_rank": prop_rank,
                "delta_vs_distance": dist_rank - prop_rank,
            }
        )
    rank_shifts.sort(key=lambda r: int(r["proposed_rank"]))
    return RunBenchmarksResponse(run_id=run_id, benchmarks=bench_out, rank_shifts=rank_shifts)


@router.get("/{run_id}/export")
def export_run(
    run_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
    format: Annotated[str, Query(pattern="^(csv|json)$")] = "csv",
) -> StreamingResponse:
    run = db.scalar(
        select(AnalysisRun)
        .options(joinedload(AnalysisRun.source))
        .where(AnalysisRun.id == run_id)
    )
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    ensure_resource_access(run.owner_id, user, f"Run {run_id} not found")

    events = list(
        db.scalars(
            select(ConjunctionEvent)
            .options(
                joinedload(ConjunctionEvent.object_a),
                joinedload(ConjunctionEvent.object_b),
                joinedload(ConjunctionEvent.assessment),
            )
            .where(ConjunctionEvent.run_id == run_id)
        ).all()
    )
    events.sort(key=lambda e: e.assessment.priority_rank if e.assessment else 999999)

    if format == "json":
        bundle = {
            "advisory_notice": ADVISORY_NOTICE,
            "run": build_run_out(db, run).model_dump(mode="json"),
            "source_sha256": run.source.sha256_hash if run.source else None,
            "events": [
                {
                    "event_id": str(ev.id),
                    "event_key": ev.event_key,
                    "object_a_norad_id": ev.object_a.norad_id,
                    "object_a_name": ev.object_a.name,
                    "object_b_norad_id": ev.object_b.norad_id,
                    "object_b_name": ev.object_b.name,
                    "tca_utc": ev.tca_utc.isoformat(),
                    "miss_distance_km": ev.miss_distance_km,
                    "relative_velocity_km_s": ev.relative_velocity_km_s,
                    "ric_miss": ev.ric_miss_json,
                    "assessment": (
                        {
                            "uncertainty_mode": ev.assessment.uncertainty_mode,
                            "formal_pc": ev.assessment.formal_pc,
                            "proxy_uncertainty_index": ev.assessment.proxy_uncertainty_index,
                            "max_element_age_hours": ev.assessment.max_element_age_hours,
                            "propagation_horizon_hours": ev.assessment.propagation_horizon_hours,
                            "quality_flags": ev.assessment.quality_flags,
                            "priority_score": ev.assessment.priority_score,
                            "priority_rank": ev.assessment.priority_rank,
                            "factor_breakdown": ev.assessment.factor_breakdown,
                            "explanation_text": ev.assessment.explanation_text,
                            "caveat": ev.assessment.caveat,
                        }
                        if ev.assessment
                        else None
                    ),
                }
                for ev in events
            ],
        }

        def _iter_json() -> Iterator[bytes]:
            yield json.dumps(bundle, indent=2).encode("utf-8")

        return StreamingResponse(
            _iter_json(),
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="orbitalguard_run_{run_id}.json"'
            },
        )

    def _iter_csv() -> Iterator[bytes]:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([f"# {ADVISORY_NOTICE}"])
        writer.writerow(
            [
                f"# run_id={run.id}",
                f"source_sha256={run.source.sha256_hash if run.source else ''}",
                f"software_version={run.software_version}",
            ]
        )
        writer.writerow(
            [
                "priority_rank",
                "priority_score",
                "event_id",
                "object_a_norad_id",
                "object_a_name",
                "object_b_norad_id",
                "object_b_name",
                "tca_utc",
                "miss_distance_km",
                "relative_velocity_km_s",
                "uncertainty_mode",
                "formal_pc",
                "proxy_uncertainty_index",
                "max_element_age_hours",
                "stale_data_flag",
                "drag_sensitivity_flag",
                "factor_breakdown_json",
                "explanation_text",
                "caveat",
            ]
        )
        yield buf.getvalue().encode("utf-8")
        buf.seek(0)
        buf.truncate(0)

        for ev in events:
            ass = ev.assessment
            writer.writerow(
                [
                    ass.priority_rank if ass else "",
                    f"{ass.priority_score:.4f}" if ass else "",
                    str(ev.id),
                    ev.object_a.norad_id,
                    ev.object_a.name,
                    ev.object_b.norad_id,
                    ev.object_b.name,
                    ev.tca_utc.isoformat(),
                    f"{ev.miss_distance_km:.6f}",
                    f"{ev.relative_velocity_km_s:.6f}",
                    ass.uncertainty_mode if ass else "",
                    ass.formal_pc if ass and ass.formal_pc is not None else "",
                    f"{ass.proxy_uncertainty_index:.4f}" if ass else "",
                    f"{ass.max_element_age_hours:.2f}" if ass else "",
                    bool(ass.quality_flags.get("stale_data_flag")) if ass else False,
                    bool(ass.quality_flags.get("drag_sensitivity_flag")) if ass else False,
                    json.dumps(ass.factor_breakdown) if ass else "[]",
                    ass.explanation_text if ass else "",
                    ass.caveat if ass else "",
                ]
            )
            yield buf.getvalue().encode("utf-8")
            buf.seek(0)
            buf.truncate(0)

    return StreamingResponse(
        _iter_csv(),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="orbitalguard_run_{run_id}.csv"'
        },
    )
