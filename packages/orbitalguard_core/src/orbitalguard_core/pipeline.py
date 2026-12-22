"""End-to-end framework-free pipeline runner and encounter geometry generator."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np

from orbitalguard_core.benchmarks import evaluate_baselines
from orbitalguard_core.constants import (
    DEFAULT_SCREENING_THRESHOLD_KM,
    DEFAULT_STALE_THRESHOLD_HOURS,
    DEFAULT_STEP_SECONDS,
)
from orbitalguard_core.prioritisation import prioritise_events
from orbitalguard_core.propagation import (
    build_geodetic_point,
    build_satrec,
    gmst_rad_utc,
    propagate_single,
    surface_nadir_teme,
)
from orbitalguard_core.schemas import (
    AssessedConjunctionEvent,
    BaselineComparisonMetrics,
    CovarianceRecord,
    EncounterGeometry,
    GeodeticPoint,
    OrbitalElementRecord,
    PrioritisationWeights,
    PropagationBatchResult,
    SeparationPoint,
    ensure_utc,
)
from orbitalguard_core.screening import screen_conjunctions
from orbitalguard_core.uncertainty import assess_uncertainty


@dataclass
class ScreeningPipelineOutput:
    events: list[AssessedConjunctionEvent]
    benchmarks: list[BaselineComparisonMetrics]
    batch: PropagationBatchResult
    uncertainty_mode_coverage: float
    explanation_coverage: float


def run_screening_pipeline(
    records: list[OrbitalElementRecord],
    start_time_utc: datetime,
    end_time_utc: datetime,
    step_seconds: int = DEFAULT_STEP_SECONDS,
    threshold_km: float = DEFAULT_SCREENING_THRESHOLD_KM,
    weights: PrioritisationWeights | None = None,
    watchlist_norad_ids: set[int] | None = None,
    watchlist_only: bool = False,
    covariances: dict[int, CovarianceRecord] | None = None,
    stale_threshold_hours: float = DEFAULT_STALE_THRESHOLD_HOURS,
    stage_callback: Callable[[str], None] | None = None,
) -> ScreeningPipelineOutput:
    """Execute Propagation -> Screening -> Uncertainty -> Prioritisation -> Benchmarking."""
    start_utc = ensure_utc(start_time_utc)
    end_utc = ensure_utc(end_time_utc)
    max_horizon_hours = max((end_utc - start_utc).total_seconds() / 3600.0, 1e-6)

    if stage_callback:
        stage_callback("PROPAGATING")
    from orbitalguard_core.propagation import propagate_batch

    ordered = sorted(records, key=lambda r: r.norad_id)
    batch = propagate_batch(ordered, start_utc, end_utc, step_seconds=step_seconds)

    if stage_callback:
        stage_callback("SCREENING")
    candidates, batch = screen_conjunctions(
        records=ordered,
        start_time_utc=start_utc,
        end_time_utc=end_utc,
        threshold_km=threshold_km,
        step_seconds=step_seconds,
        watchlist_norad_ids=watchlist_norad_ids,
        watchlist_only=watchlist_only,
        batch_result=batch,
    )

    if stage_callback:
        stage_callback("ASSESSING")
    by_norad = {rec.norad_id: rec for rec in ordered}
    assessed_inputs = []
    for cand in candidates:
        rec_a = by_norad[cand.object_a_norad_id]
        rec_b = by_norad[cand.object_b_norad_id]
        unc = assess_uncertainty(
            candidate=cand,
            rec_a=rec_a,
            rec_b=rec_b,
            run_start_utc=start_utc,
            covariances=covariances,
            stale_threshold_hours=stale_threshold_hours,
            watchlist_norad_ids=watchlist_norad_ids,
        )
        assessed_inputs.append((cand, unc, rec_a, rec_b))

    events = prioritise_events(
        items=assessed_inputs,
        weights=weights,
        threshold_km=threshold_km,
        max_horizon_hours=max_horizon_hours,
        watchlist_norad_ids=watchlist_norad_ids,
    )

    if stage_callback:
        stage_callback("BENCHMARKING")
    benchmarks = evaluate_baselines(events)

    n_ev = len(events)
    unc_cov = (
        sum(1 for ev in events if ev.uncertainty.uncertainty_mode is not None) / n_ev
        if n_ev > 0
        else 1.0
    )
    exp_cov = (
        sum(1 for ev in events if bool(ev.priority.explanation_text.strip())) / n_ev
        if n_ev > 0
        else 1.0
    )
    return ScreeningPipelineOutput(
        events=events,
        benchmarks=benchmarks,
        batch=batch,
        uncertainty_mode_coverage=unc_cov,
        explanation_coverage=exp_cov,
    )


def compute_encounter_geometry(
    rec_a: OrbitalElementRecord,
    rec_b: OrbitalElementRecord,
    tca_utc: datetime,
    window_minutes: int = 15,
    sample_step_seconds: int = 15,
    orbit_points: int = 120,
) -> EncounterGeometry:
    """Generate relative-separation time series and full-orbit TEME trajectories for 3D UI."""
    tca = ensure_utc(tca_utc)
    sat_a = build_satrec(rec_a)
    sat_b = build_satrec(rec_b)

    start_win = tca - timedelta(minutes=window_minutes)
    total_sec = window_minutes * 2 * 60
    n_samples = (total_sec // sample_step_seconds) + 1

    separation_series: list[SeparationPoint] = []
    window_gmst_rad: list[float] = []
    window_geodetic_a: list[GeodeticPoint] = []
    traj_a_window: list[list[float]] = []
    traj_b_window: list[list[float]] = []

    for k in range(n_samples):
        dt = start_win + timedelta(seconds=k * sample_step_seconds)
        offset_s = (dt - tca).total_seconds()
        err_a, ra, va = propagate_single(sat_a, dt)
        err_b, rb, vb = propagate_single(sat_b, dt)
        if err_a == 0 and err_b == 0 and np.all(np.isfinite(ra)) and np.all(np.isfinite(rb)):
            dist = float(np.linalg.norm(ra - rb))
            rel_vel = float(np.linalg.norm(va - vb))
            separation_series.append(
                SeparationPoint(
                    timestamp_utc=dt.isoformat(),
                    offset_seconds=offset_s,
                    distance_km=dist,
                    relative_velocity_km_s=rel_vel,
                )
            )
            window_gmst_rad.append(gmst_rad_utc(dt))
            window_geodetic_a.append(build_geodetic_point(ra, dt))
            traj_a_window.append([float(ra[0]), float(ra[1]), float(ra[2])])
            traj_b_window.append([float(rb[0]), float(rb[1]), float(rb[2])])

    # Full orbital revolution paths around TCA for 3D Earth globe rendering
    period_a_s = 86400.0 / rec_a.mean_motion_rev_day
    period_b_s = 86400.0 / rec_b.mean_motion_rev_day

    orbit_a: list[list[float]] = []
    orbit_b: list[list[float]] = []
    for k in range(orbit_points + 1):
        frac = (k / orbit_points) - 0.5
        dt_a = tca + timedelta(seconds=frac * period_a_s)
        dt_b = tca + timedelta(seconds=frac * period_b_s)
        ea, ra, _ = propagate_single(sat_a, dt_a)
        eb, rb, _ = propagate_single(sat_b, dt_b)
        if ea == 0 and np.all(np.isfinite(ra)):
            orbit_a.append([float(ra[0]), float(ra[1]), float(ra[2])])
        if eb == 0 and np.all(np.isfinite(rb)):
            orbit_b.append([float(rb[0]), float(rb[1]), float(rb[2])])

    _, ra_tca, _ = propagate_single(sat_a, tca)
    _, rb_tca, _ = propagate_single(sat_b, tca)
    tca_midpoint = 0.5 * (ra_tca + rb_tca)
    tca_geodetic = build_geodetic_point(tca_midpoint, tca)

    return EncounterGeometry(
        tca_utc=tca.isoformat(),
        object_a_norad_id=rec_a.norad_id,
        object_b_norad_id=rec_b.norad_id,
        tca_position_a_km=[float(x) for x in ra_tca],
        tca_position_b_km=[float(x) for x in rb_tca],
        tca_geodetic=tca_geodetic,
        gmst_rad_at_tca=gmst_rad_utc(tca),
        surface_nadir_a_km=surface_nadir_teme(tca_midpoint),
        separation_series=separation_series,
        window_gmst_rad=window_gmst_rad,
        window_geodetic_a=window_geodetic_a,
        window_trajectory_a_km=traj_a_window,
        window_trajectory_b_km=traj_b_window,
        orbit_path_a_km=orbit_a,
        orbit_path_b_km=orbit_b,
    )
