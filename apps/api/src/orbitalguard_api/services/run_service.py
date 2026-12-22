"""Screening run creation, execution, deterministic replay, and benchmark queries."""

from __future__ import annotations

import time
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from orbitalguard_api.db.models import (
    AnalysisRun,
    BenchmarkResult,
    ConjunctionEvent,
    DataSource,
    EventAssessment,
    OrbitalElementSet,
    Watchlist,
)
from orbitalguard_api.metrics import EVENTS_SCREENED_GAUGE, RUN_DURATION_SECONDS, RUNS_TOTAL
from orbitalguard_api.schemas import CreateRunRequest, RunOut
from orbitalguard_api.services.alert_service import evaluate_alerts_for_run
from orbitalguard_api.services.pubsub import publish_run_stage
from orbitalguard_core.constants import SOFTWARE_VERSION
from orbitalguard_core.pipeline import run_screening_pipeline
from orbitalguard_core.schemas import (
    CovarianceRecord,
    OrbitalElementRecord,
    PrioritisationWeights,
    UncertaintyMode,
    ensure_utc,
)


def create_queued_run(
    db: Session,
    payload: CreateRunRequest,
    owner_id: uuid.UUID | None = None,
) -> AnalysisRun:
    source = db.get(DataSource, payload.source_id)
    if source is None:
        raise ValueError(f"DataSource {payload.source_id} not found")

    watchlist: Watchlist | None = None
    if payload.watchlist_id is not None:
        watchlist = db.get(Watchlist, payload.watchlist_id)
        if watchlist is None:
            raise ValueError(f"Watchlist {payload.watchlist_id} not found")

    if payload.start_time_utc is not None:
        start_utc = ensure_utc(payload.start_time_utc)
    else:
        newest_epoch = db.scalar(
            select(func.max(OrbitalElementSet.epoch_utc)).where(
                OrbitalElementSet.source_id == source.id
            )
        )
        start_utc = ensure_utc(newest_epoch or source.retrieved_at)

    end_utc = start_utc + timedelta(hours=payload.horizon_hours)

    weights_obj = payload.weights
    if weights_obj is None and watchlist is not None and watchlist.weight_profile:
        weights_obj = PrioritisationWeights.model_validate(watchlist.weight_profile)
    if weights_obj is None:
        weights_obj = PrioritisationWeights()
    normalized_weights = weights_obj.normalized()

    config_json: dict[str, Any] = {
        "weights": normalized_weights.model_dump(mode="json"),
        "stale_threshold_hours": payload.stale_threshold_hours,
        "watchlist_only": payload.watchlist_only,
        "horizon_hours": payload.horizon_hours,
        "covariances": (
            [c.model_dump(mode="json") for c in payload.covariances]
            if payload.covariances
            else None
        ),
    }

    run = AnalysisRun(
        source_id=source.id,
        watchlist_id=watchlist.id if watchlist else None,
        status="QUEUED",
        stage="QUEUED",
        start_time_utc=start_utc,
        end_time_utc=end_utc,
        step_seconds=payload.step_seconds,
        threshold_km=payload.threshold_km,
        config_json=config_json,
        software_version=SOFTWARE_VERSION,
        owner_id=owner_id,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    publish_run_stage(run.id, "QUEUED", "QUEUED")
    return run


def create_replay_run(
    db: Session,
    original_run_id: uuid.UUID,
    override_weights: PrioritisationWeights | None = None,
    owner_id: uuid.UUID | None = None,
) -> AnalysisRun:
    original = db.get(AnalysisRun, original_run_id)
    if original is None:
        raise ValueError(f"AnalysisRun {original_run_id} not found")

    new_cfg = dict(original.config_json or {})
    if override_weights is not None:
        new_cfg["weights"] = override_weights.normalized().model_dump(mode="json")
    new_cfg["replayed_from_run_id"] = str(original.id)

    replay = AnalysisRun(
        source_id=original.source_id,
        watchlist_id=original.watchlist_id,
        status="QUEUED",
        stage="QUEUED",
        start_time_utc=original.start_time_utc,
        end_time_utc=original.end_time_utc,
        step_seconds=original.step_seconds,
        threshold_km=original.threshold_km,
        config_json=new_cfg,
        software_version=SOFTWARE_VERSION,
        owner_id=owner_id if owner_id is not None else original.owner_id,
    )
    db.add(replay)
    db.commit()
    db.refresh(replay)
    publish_run_stage(replay.id, "QUEUED", "QUEUED")
    return replay


def execute_screening_run(db: Session, run_id: uuid.UUID) -> AnalysisRun:
    """Execute full screening pipeline for a queued run and persist all artifacts."""
    run = db.get(AnalysisRun, run_id)
    if run is None:
        raise ValueError(f"AnalysisRun {run_id} not found")

    t_start = time.perf_counter()
    try:
        run.status = "RUNNING"
        run.stage = "INGESTING"
        db.commit()
        publish_run_stage(run.id, "INGESTING", "RUNNING")

        elem_rows = db.scalars(
            select(OrbitalElementSet)
            .options(joinedload(OrbitalElementSet.orbital_object))
            .where(OrbitalElementSet.source_id == run.source_id)
        ).all()

        records: list[OrbitalElementRecord] = []
        elem_id_by_norad: dict[int, tuple[uuid.UUID, uuid.UUID]] = {}
        for row in elem_rows:
            rec = OrbitalElementRecord.model_validate(row.normalized_record)
            records.append(rec)
            elem_id_by_norad[rec.norad_id] = (row.object_id, row.id)

        watchlist_norad_ids: set[int] | None = None
        if run.watchlist_id is not None:
            wl = db.get(Watchlist, run.watchlist_id)
            if wl is not None:
                watchlist_norad_ids = {int(x) for x in wl.norad_ids}

        cfg = dict(run.config_json or {})
        weights = PrioritisationWeights.model_validate(cfg.get("weights") or {})
        stale_threshold_h = float(cfg.get("stale_threshold_hours", 72.0))
        watchlist_only = bool(cfg.get("watchlist_only", False))

        # Load covariances from run config override or snapshot default
        source = db.get(DataSource, run.source_id)
        cov_raw = cfg.get("covariances") or (source.covariances_json if source else None) or []
        cov_map: dict[int, CovarianceRecord] = {}
        for item in cov_raw:
            cov_rec = CovarianceRecord.model_validate(item)
            cov_map[cov_rec.norad_id] = cov_rec

        def _on_stage(stage: str) -> None:
            run.stage = stage
            db.commit()
            publish_run_stage(run.id, stage, "RUNNING")

        output = run_screening_pipeline(
            records=records,
            start_time_utc=run.start_time_utc,
            end_time_utc=run.end_time_utc,
            step_seconds=run.step_seconds,
            threshold_km=run.threshold_km,
            weights=weights,
            watchlist_norad_ids=watchlist_norad_ids,
            watchlist_only=watchlist_only,
            covariances=cov_map or None,
            stale_threshold_hours=stale_threshold_h,
            stage_callback=_on_stage,
        )

        # Persist events and assessments
        proxy_count = 0
        cov_count = 0
        for ev in output.events:
            cand = ev.candidate
            obj_a_id, elem_a_id = elem_id_by_norad[cand.object_a_norad_id]
            obj_b_id, elem_b_id = elem_id_by_norad[cand.object_b_norad_id]

            db_ev = ConjunctionEvent(
                run_id=run.id,
                object_a_id=obj_a_id,
                object_b_id=obj_b_id,
                element_a_id=elem_a_id,
                element_b_id=elem_b_id,
                event_key=ev.event_key,
                tca_utc=cand.tca_utc,
                miss_distance_km=cand.miss_distance_km,
                relative_velocity_km_s=cand.relative_velocity_km_s,
                ric_miss_json=cand.ric_miss.model_dump(mode="json"),
                state_json={
                    "position_a_km": cand.position_a_km,
                    "velocity_a_km_s": cand.velocity_a_km_s,
                    "position_b_km": cand.position_b_km,
                    "velocity_b_km_s": cand.velocity_b_km_s,
                    "coarse_hits": cand.coarse_hits,
                },
            )
            db.add(db_ev)
            db.flush()

            unc = ev.uncertainty
            if unc.uncertainty_mode == UncertaintyMode.PROXY_ONLY:
                proxy_count += 1
            else:
                cov_count += 1

            db.add(
                EventAssessment(
                    event_id=db_ev.id,
                    uncertainty_mode=unc.uncertainty_mode.value,
                    formal_pc=unc.formal_pc,
                    proxy_uncertainty_index=unc.proxy_uncertainty_index,
                    element_age_hours_a=unc.element_age_hours_a,
                    element_age_hours_b=unc.element_age_hours_b,
                    max_element_age_hours=unc.max_element_age_hours,
                    propagation_horizon_hours=unc.propagation_horizon_hours,
                    quality_flags=unc.quality_flags.model_dump(mode="json"),
                    caveat=unc.caveat,
                    priority_score=ev.priority.priority_score,
                    priority_rank=ev.priority.priority_rank,
                    factor_breakdown=[
                        f.model_dump(mode="json") for f in ev.priority.factor_breakdown
                    ],
                    explanation_text=ev.priority.explanation_text,
                )
            )

        for bench in output.benchmarks:
            db.add(
                BenchmarkResult(
                    run_id=run.id,
                    baseline_name=bench.baseline_name,
                    metrics_json={
                        "spearman_vs_proposed": bench.spearman_vs_proposed,
                        "spearman_p_value": bench.spearman_p_value,
                        "top_k_overlap": {str(k): v for k, v in bench.top_k_overlap.items()},
                        "top_k_stale_promoted": {
                            str(k): v for k, v in bench.top_k_stale_promoted.items()
                        },
                        "top_k_high_uncertainty_promoted": {
                            str(k): v for k, v in bench.top_k_high_uncertainty_promoted.items()
                        },
                    },
                    rank_map_json=bench.rank_map,
                )
            )

        elapsed_ms = (time.perf_counter() - t_start) * 1000.0
        cfg["summary"] = {
            "object_count": len(records),
            "event_count": len(output.events),
            "uncertainty_mode_coverage": output.uncertainty_mode_coverage,
            "explanation_coverage": output.explanation_coverage,
            "proxy_only_count": proxy_count,
            "covariance_available_count": cov_count,
            "failed_object_count": len(output.batch.failed_objects),
            "failed_objects": {str(k): v for k, v in output.batch.failed_objects.items()},
        }
        run.config_json = cfg
        run.runtime_ms = elapsed_ms
        run.status = "COMPLETED"
        run.stage = "COMPLETED"
        db.commit()
        db.refresh(run)

        RUNS_TOTAL.labels(status="COMPLETED").inc()
        RUN_DURATION_SECONDS.observe(elapsed_ms / 1000.0)
        EVENTS_SCREENED_GAUGE.set(len(output.events))
        publish_run_stage(run.id, "COMPLETED", "COMPLETED")

        evaluate_alerts_for_run(db, run.id)
        return run
    except Exception as exc:
        run.status = "FAILED"
        run.stage = "FAILED"
        run.error_message = str(exc)
        run.runtime_ms = (time.perf_counter() - t_start) * 1000.0
        db.commit()
        RUNS_TOTAL.labels(status="FAILED").inc()
        publish_run_stage(run.id, "FAILED", "FAILED", detail=str(exc))
        raise


def build_run_out(db: Session, run: AnalysisRun) -> RunOut:
    summary = dict((run.config_json or {}).get("summary") or {})
    source_name = run.source.source_name if run.source else None

    if "event_count" in summary:
        event_count = int(summary["event_count"])
        obj_count = int(summary.get("object_count", 0))
        unc_cov = float(summary.get("uncertainty_mode_coverage", 1.0))
        exp_cov = float(summary.get("explanation_coverage", 1.0))
        proxy_cnt = int(summary.get("proxy_only_count", 0))
        cov_cnt = int(summary.get("covariance_available_count", 0))
        failed_cnt = int(summary.get("failed_object_count", 0))
    else:
        event_count = int(
            db.scalar(
                select(func.count(ConjunctionEvent.id)).where(ConjunctionEvent.run_id == run.id)
            )
            or 0
        )
        obj_count = int(
            db.scalar(
                select(func.count(OrbitalElementSet.id)).where(
                    OrbitalElementSet.source_id == run.source_id
                )
            )
            or 0
        )
        unc_cov = 1.0
        exp_cov = 1.0
        proxy_cnt = event_count
        cov_cnt = 0
        failed_cnt = 0

    return RunOut(
        id=run.id,
        source_id=run.source_id,
        source_name=source_name,
        watchlist_id=run.watchlist_id,
        status=run.status,
        stage=run.stage,
        start_time_utc=run.start_time_utc,
        end_time_utc=run.end_time_utc,
        step_seconds=run.step_seconds,
        threshold_km=run.threshold_km,
        config_json=run.config_json or {},
        runtime_ms=run.runtime_ms,
        software_version=run.software_version,
        error_message=run.error_message,
        created_at=run.created_at,
        object_count=obj_count,
        event_count=event_count,
        uncertainty_mode_coverage=unc_cov,
        explanation_coverage=exp_cov,
        proxy_only_count=proxy_cnt,
        covariance_available_count=cov_cnt,
        failed_object_count=failed_cnt,
    )
