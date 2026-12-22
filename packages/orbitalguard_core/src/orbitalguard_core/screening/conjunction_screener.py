"""Two-phase conjunction screening: shell pre-filter, cKDTree+segment, Brent TCA refinement."""

from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import minimize_scalar
from scipy.spatial import cKDTree
from sgp4.api import Satrec

from orbitalguard_core.constants import (
    ALTITUDE_SHELL_BUFFER_KM,
    DEFAULT_DEDUP_WINDOW_SECONDS,
    DEFAULT_SCREENING_THRESHOLD_KM,
    DEFAULT_STEP_SECONDS,
)
from orbitalguard_core.propagation import build_satrec, datetime_to_jd_fr, propagate_batch
from orbitalguard_core.schemas import (
    ConjunctionCandidate,
    OrbitalElementRecord,
    PropagationBatchResult,
    RICMiss,
    ensure_utc,
)


def shell_overlap_filter(
    rec_a: OrbitalElementRecord,
    rec_b: OrbitalElementRecord,
    threshold_km: float,
    buffer_km: float = ALTITUDE_SHELL_BUFFER_KM,
) -> bool:
    """Return True if radial altitude shells overlap within threshold + safety buffer."""
    max_perigee = max(rec_a.perigee_km, rec_b.perigee_km)
    min_apogee = min(rec_a.apogee_km, rec_b.apogee_km)
    return (max_perigee - (threshold_km + buffer_km)) <= min_apogee


def compute_ric_miss(
    r_a_km: NDArray[np.float64],
    v_a_km_s: NDArray[np.float64],
    r_b_km: NDArray[np.float64],
) -> RICMiss:
    """Compute Radial / In-Track / Cross-Track relative miss vector centered on object A."""
    r_norm = float(np.linalg.norm(r_a_km))
    if r_norm == 0.0:
        delta = r_b_km - r_a_km
        return RICMiss(
            radial_km=float(delta[0]),
            in_track_km=float(delta[1]),
            cross_track_km=float(delta[2]),
        )
    r_hat = r_a_km / r_norm
    h_vec = np.cross(r_a_km, v_a_km_s)
    h_norm = float(np.linalg.norm(h_vec))
    if h_norm == 0.0:
        delta = r_b_km - r_a_km
        return RICMiss(
            radial_km=float(np.dot(delta, r_hat)),
            in_track_km=0.0,
            cross_track_km=0.0,
        )
    c_hat = h_vec / h_norm
    i_hat = np.cross(c_hat, r_hat)
    delta = r_b_km - r_a_km
    return RICMiss(
        radial_km=float(np.dot(delta, r_hat)),
        in_track_km=float(np.dot(delta, i_hat)),
        cross_track_km=float(np.dot(delta, c_hat)),
    )


def _segment_min_distance(
    ra0: NDArray[np.float64],
    ra1: NDArray[np.float64],
    rb0: NDArray[np.float64],
    rb1: NDArray[np.float64],
) -> float:
    """Minimum distance between linearly interpolated segments on [0, 1]."""
    d0 = ra0 - rb0
    dv = (ra1 - ra0) - (rb1 - rb0)
    dv_sq = float(np.dot(dv, dv))
    if dv_sq <= 1e-18:
        return float(np.linalg.norm(d0))
    tau = float(-np.dot(d0, dv) / dv_sq)
    tau = max(0.0, min(1.0, tau))
    return float(np.linalg.norm(d0 + dv * tau))


def _merge_intervals(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if not intervals:
        return []
    ordered = sorted(intervals)
    merged: list[tuple[float, float]] = [ordered[0]]
    for start, end in ordered[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def _eval_pair_distance(
    sat_a: Satrec,
    sat_b: Satrec,
    base_time_utc: datetime,
    offset_seconds: float,
) -> tuple[
    float,
    NDArray[np.float64],
    NDArray[np.float64],
    NDArray[np.float64],
    NDArray[np.float64],
]:
    dt = base_time_utc + timedelta(seconds=offset_seconds)
    jd, fr = datetime_to_jd_fr(dt)
    err_a, ra, va = sat_a.sgp4(jd, fr)
    err_b, rb, vb = sat_b.sgp4(jd, fr)
    if err_a != 0 or err_b != 0:
        return float("inf"), np.zeros(3), np.zeros(3), np.zeros(3), np.zeros(3)
    ra_arr = np.asarray(ra, dtype=np.float64)
    va_arr = np.asarray(va, dtype=np.float64)
    rb_arr = np.asarray(rb, dtype=np.float64)
    vb_arr = np.asarray(vb, dtype=np.float64)
    if not (np.all(np.isfinite(ra_arr)) and np.all(np.isfinite(rb_arr))):
        return float("inf"), ra_arr, va_arr, rb_arr, vb_arr
    dist = float(np.linalg.norm(ra_arr - rb_arr))
    return dist, ra_arr, va_arr, rb_arr, vb_arr


def _refine_window_tca(
    sat_a: Satrec,
    sat_b: Satrec,
    base_time_utc: datetime,
    win_start_s: float,
    win_end_s: float,
    sample_dt_s: float = 10.0,
) -> list[
    tuple[
        float,
        float,
        NDArray[np.float64],
        NDArray[np.float64],
        NDArray[np.float64],
        NDArray[np.float64],
    ]
]:
    """Refine all local minima inside a coarse window using dense bracketing + Brent's method."""
    span = max(1.0, win_end_s - win_start_s)
    n_samples = max(5, int(np.ceil(span / sample_dt_s)) + 1)
    grid = np.linspace(win_start_s, win_end_s, n_samples)
    dists = np.array(
        [_eval_pair_distance(sat_a, sat_b, base_time_utc, float(t))[0] for t in grid],
        dtype=np.float64,
    )

    # Identify discrete local-minimum brackets so fast crossings inside wide windows aren't skipped
    brackets: list[tuple[float, float]] = []
    for k in range(len(grid)):
        left_ok = k == 0 or dists[k] <= dists[k - 1]
        right_ok = k == len(grid) - 1 or dists[k] <= dists[k + 1]
        if left_ok and right_ok and np.isfinite(dists[k]):
            lo = float(grid[max(0, k - 1)])
            hi = float(grid[min(len(grid) - 1, k + 1)])
            if hi > lo:
                brackets.append((lo, hi))

    if not brackets:
        brackets = [(win_start_s, win_end_s)]

    refined: list[
        tuple[
            float,
            float,
            NDArray[np.float64],
            NDArray[np.float64],
            NDArray[np.float64],
            NDArray[np.float64],
        ]
    ] = []
    for lo, hi in brackets:
        def _obj(t_sec: float) -> float:
            return _eval_pair_distance(sat_a, sat_b, base_time_utc, float(t_sec))[0]

        res = minimize_scalar(
            _obj,
            bounds=(lo, hi),
            method="bounded",
            options={"xatol": 1e-4},
        )
        t_star = float(res.x)
        dist, ra, va, rb, vb = _eval_pair_distance(sat_a, sat_b, base_time_utc, t_star)
        if np.isfinite(dist):
            refined.append((t_star, dist, ra, va, rb, vb))
    return refined


def screen_conjunctions(
    records: list[OrbitalElementRecord],
    start_time_utc: datetime,
    end_time_utc: datetime,
    threshold_km: float = DEFAULT_SCREENING_THRESHOLD_KM,
    step_seconds: int = DEFAULT_STEP_SECONDS,
    dedup_window_seconds: float = DEFAULT_DEDUP_WINDOW_SECONDS,
    watchlist_norad_ids: set[int] | None = None,
    watchlist_only: bool = False,
    batch_result: PropagationBatchResult | None = None,
) -> tuple[list[ConjunctionCandidate], PropagationBatchResult]:
    """Run 3-stage conjunction screening: shell pre-filter, cKDTree, Brent TCA refinement."""
    if len(records) < 2:
        empty_batch = batch_result or propagate_batch(
            records, start_time_utc, end_time_utc, step_seconds=step_seconds
        )
        return [], empty_batch

    start_utc = ensure_utc(start_time_utc)
    end_utc = ensure_utc(end_time_utc)

    # Order records canonically by norad_id for determinism
    ordered_records = sorted(records, key=lambda r: r.norad_id)
    batch = batch_result or propagate_batch(
        ordered_records, start_utc, end_utc, step_seconds=step_seconds
    )

    n_objects = len(ordered_records)
    n_steps = len(batch.times_utc)
    if n_steps == 0:
        return [], batch

    time_offsets_s = np.array(
        [(t - start_utc).total_seconds() for t in batch.times_utc],
        dtype=np.float64,
    )
    total_duration_s = float(time_offsets_s[-1])
    coarse_threshold_km = max(threshold_km * 3.0, 50.0)

    # Pre-compute shell compatibility helper and watchlist filter
    watch_set = watchlist_norad_ids or set()
    pair_shell_cache: dict[tuple[int, int], bool] = {}

    def _pair_allowed(idx_i: int, idx_j: int) -> bool:
        a, b = (idx_i, idx_j) if idx_i < idx_j else (idx_j, idx_i)
        rec_a = ordered_records[a]
        rec_b = ordered_records[b]
        if (
            watchlist_only
            and watch_set
            and rec_a.norad_id not in watch_set
            and rec_b.norad_id not in watch_set
        ):
            return False
        cached = pair_shell_cache.get((a, b))
        if cached is not None:
            return cached
        ok = shell_overlap_filter(rec_a, rec_b, threshold_km=threshold_km)
        pair_shell_cache[(a, b)] = ok
        return ok

    # Stage 2A & 2B: Broad-phase cKDTree at steps and consecutive segment midpoints
    candidate_windows: dict[tuple[int, int], list[tuple[float, float]]] = {}

    def _add_hit(idx_i: int, idx_j: int, win_lo: float, win_hi: float) -> None:
        a, b = (idx_i, idx_j) if idx_i < idx_j else (idx_j, idx_i)
        lo = max(0.0, win_lo)
        hi = min(total_duration_s, win_hi)
        if hi > lo:
            candidate_windows.setdefault((a, b), []).append((lo, hi))

    for k in range(n_steps):
        valid_indices = np.flatnonzero(batch.valid_mask[:, k])
        if valid_indices.size < 2:
            continue
        pts = batch.positions_km[valid_indices, k, :]
        tree = cKDTree(pts)
        for local_a, local_b in tree.query_pairs(r=coarse_threshold_km):
            idx_a = int(valid_indices[local_a])
            idx_b = int(valid_indices[local_b])
            if _pair_allowed(idx_a, idx_b):
                t_k = float(time_offsets_s[k])
                _add_hit(idx_a, idx_b, t_k - step_seconds, t_k + step_seconds)

        # Consecutive linear segment check on [t_k, t_{k+1}] to catch fast flybys
        if k + 1 < n_steps:
            both_valid = np.flatnonzero(batch.valid_mask[:, k] & batch.valid_mask[:, k + 1])
            if both_valid.size < 2:
                continue
            p0 = batch.positions_km[both_valid, k, :]
            p1 = batch.positions_km[both_valid, k + 1, :]
            midpoints = 0.5 * (p0 + p1)
            half_chord_max = float(np.max(0.5 * np.linalg.norm(p1 - p0, axis=1)))
            dt_k = float(time_offsets_s[k + 1] - time_offsets_s[k])
            # Sagitta safety bound for curved orbit over linear chord (~0.5 * a * dt^2)
            sagitta_margin = 0.25 * 0.01 * (dt_k**2)
            midpoint_radius = coarse_threshold_km + 2.0 * half_chord_max + sagitta_margin
            mid_tree = cKDTree(midpoints)
            for local_a, local_b in mid_tree.query_pairs(r=midpoint_radius):
                idx_a = int(both_valid[local_a])
                idx_b = int(both_valid[local_b])
                if not _pair_allowed(idx_a, idx_b):
                    continue
                seg_dist = _segment_min_distance(
                    batch.positions_km[idx_a, k],
                    batch.positions_km[idx_a, k + 1],
                    batch.positions_km[idx_b, k],
                    batch.positions_km[idx_b, k + 1],
                )
                if seg_dist <= coarse_threshold_km + sagitta_margin:
                    _add_hit(
                        idx_a,
                        idx_b,
                        float(time_offsets_s[k]),
                        float(time_offsets_s[k + 1]),
                    )

    # Build Satrecs lazily only for pairs that passed broad phase
    sat_cache: dict[int, Satrec] = {}

    def _get_sat(idx: int) -> Satrec:
        sat = sat_cache.get(idx)
        if sat is None:
            sat = build_satrec(ordered_records[idx])
            sat_cache[idx] = sat
        return sat

    candidates: list[ConjunctionCandidate] = []
    sample_dt = min(10.0, max(2.0, step_seconds / 6.0))

    for (idx_a, idx_b), raw_windows in sorted(candidate_windows.items()):
        rec_a = ordered_records[idx_a]
        rec_b = ordered_records[idx_b]
        # Canonical ordering by NORAD ID
        if rec_a.norad_id > rec_b.norad_id:
            idx_a, idx_b = idx_b, idx_a
            rec_a, rec_b = rec_b, rec_a

        sat_a = _get_sat(idx_a)
        sat_b = _get_sat(idx_b)
        merged_windows = _merge_intervals(raw_windows)
        coarse_hits = len(raw_windows)

        pair_events: list[ConjunctionCandidate] = []
        for win_lo, win_hi in merged_windows:
            minima = _refine_window_tca(
                sat_a, sat_b, start_utc, win_lo, win_hi, sample_dt_s=sample_dt
            )
            for t_star, dist, ra, va, rb, vb in minima:
                if dist > threshold_km:
                    continue
                tca_utc = start_utc + timedelta(seconds=t_star)
                rel_vel = float(np.linalg.norm(va - vb))
                ric = compute_ric_miss(ra, va, rb)
                pair_events.append(
                    ConjunctionCandidate(
                        object_a_norad_id=rec_a.norad_id,
                        object_b_norad_id=rec_b.norad_id,
                        object_a_name=rec_a.object_name,
                        object_b_name=rec_b.object_name,
                        tca_utc=tca_utc,
                        miss_distance_km=dist,
                        relative_velocity_km_s=rel_vel,
                        ric_miss=ric,
                        position_a_km=[float(x) for x in ra],
                        velocity_a_km_s=[float(x) for x in va],
                        position_b_km=[float(x) for x in rb],
                        velocity_b_km_s=[float(x) for x in vb],
                        coarse_hits=coarse_hits,
                    )
                )

        # De-duplicate events within dedup_window_seconds, keeping sharpest minimum
        pair_events.sort(key=lambda ev: ev.tca_utc)
        deduped: list[ConjunctionCandidate] = []
        for ev in pair_events:
            if (
                deduped
                and abs((ev.tca_utc - deduped[-1].tca_utc).total_seconds()) <= dedup_window_seconds
            ):
                if ev.miss_distance_km < deduped[-1].miss_distance_km:
                    deduped[-1] = ev
            else:
                deduped.append(ev)
        candidates.extend(deduped)

    # Deterministic canonical sort: (tca_utc, object_a_norad_id, object_b_norad_id)
    candidates.sort(key=lambda c: (c.tca_utc, c.object_a_norad_id, c.object_b_norad_id))
    _ = n_objects  # keep explicit awareness of catalog size
    return candidates, batch
