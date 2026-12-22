"""Uncertainty engine: strict COVARIANCE_AVAILABLE vs. PROXY_ONLY separation."""

from __future__ import annotations

import math
from datetime import datetime

import numpy as np
from numpy.typing import NDArray

from orbitalguard_core.constants import (
    DEFAULT_HIGH_BSTAR_THRESHOLD,
    DEFAULT_LEO_DRAG_ALTITUDE_KM,
    DEFAULT_STALE_THRESHOLD_HOURS,
    SECONDS_PER_HOUR,
)
from orbitalguard_core.schemas import (
    ConjunctionCandidate,
    CovarianceRecord,
    OrbitalElementRecord,
    QualityFlags,
    UncertaintyAssessment,
    UncertaintyMode,
    ensure_utc,
)

# Pre-computed Gauss-Legendre nodes/weights for fast deterministic 2D polar integration
_GL_R_X, _GL_R_W = np.polynomial.legendre.leggauss(48)
_GL_T_X, _GL_T_W = np.polynomial.legendre.leggauss(64)


def validate_covariance_matrix(
    cov: CovarianceRecord,
    pos_km: NDArray[np.float64],
    vel_km_s: NDArray[np.float64],
) -> tuple[bool, NDArray[np.float64] | None, str | None]:
    """Validate symmetry & positive-definiteness (Cholesky) and rotate to TEME 3x3."""
    mat = np.asarray(cov.matrix, dtype=np.float64)
    if mat.shape not in ((3, 3), (6, 6)):
        return False, None, f"Invalid covariance dimensions {mat.shape}"
    if not np.all(np.isfinite(mat)):
        return False, None, "Covariance matrix contains NaN or infinite values"

    pos_cov = mat[:3, :3].copy()
    if not np.allclose(pos_cov, pos_cov.T, rtol=1e-6, atol=1e-12):
        return False, None, "Covariance matrix failed symmetry check"
    pos_cov = 0.5 * (pos_cov + pos_cov.T)

    try:
        np.linalg.cholesky(pos_cov)
    except np.linalg.LinAlgError:
        return False, None, "Covariance matrix failed Cholesky positive-definiteness check"

    frame = cov.reference_frame.strip().upper()
    if frame in ("TEME", "ECI", "GCRF", "J2000"):
        return True, pos_cov, None

    if frame in ("RTN", "RIC", "RSW"):
        r_norm = float(np.linalg.norm(pos_km))
        h_vec = np.cross(pos_km, vel_km_s)
        h_norm = float(np.linalg.norm(h_vec))
        if r_norm <= 0.0 or h_norm <= 0.0:
            return False, None, "Cannot construct RTN/RIC rotation with degenerate state vector"
        r_hat = pos_km / r_norm
        c_hat = h_vec / h_norm
        i_hat = np.cross(c_hat, r_hat)
        dcm = np.column_stack([r_hat, i_hat, c_hat])
        rotated = dcm @ pos_cov @ dcm.T
        rotated = 0.5 * (rotated + rotated.T)
        try:
            np.linalg.cholesky(rotated)
        except np.linalg.LinAlgError:
            return False, None, "Rotated covariance failed positive-definiteness check"
        return True, rotated, None

    return False, None, f"Unsupported covariance reference frame: {cov.reference_frame!r}"


def compute_foster_2d_pc(
    r_a_km: NDArray[np.float64],
    v_a_km_s: NDArray[np.float64],
    r_b_km: NDArray[np.float64],
    v_b_km_s: NDArray[np.float64],
    cov_a_teme_km2: NDArray[np.float64],
    cov_b_teme_km2: NDArray[np.float64],
    hard_body_radius_km: float,
) -> float:
    """Compute Foster 2D Probability of Collision in the encounter B-plane."""
    if hard_body_radius_km <= 0.0:
        raise ValueError("hard_body_radius_km must be positive")

    v_rel = v_b_km_s - v_a_km_s
    v_rel_norm = float(np.linalg.norm(v_rel))
    if v_rel_norm <= 1e-12:
        raise ValueError("Relative velocity too small to define encounter B-plane")

    k_hat = v_rel / v_rel_norm
    delta_r = r_b_km - r_a_km
    b_vec = delta_r - float(np.dot(delta_r, k_hat)) * k_hat
    b_norm = float(np.linalg.norm(b_vec))
    if b_norm > 1e-12:
        i_hat = b_vec / b_norm
    else:
        trial = np.array([1.0, 0.0, 0.0]) if abs(k_hat[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
        ortho = np.cross(k_hat, trial)
        i_hat = ortho / float(np.linalg.norm(ortho))
    j_hat = np.cross(k_hat, i_hat)

    proj = np.vstack([i_hat, j_hat])  # 2x3
    cov_combined = cov_a_teme_km2 + cov_b_teme_km2
    cov_2d = proj @ cov_combined @ proj.T
    cov_2d = 0.5 * (cov_2d + cov_2d.T)

    det_2d = float(np.linalg.det(cov_2d))
    if det_2d <= 0.0:
        raise ValueError("Combined 2D B-plane covariance is singular")
    inv_cov_2d = np.linalg.inv(cov_2d)
    b_2d = proj @ delta_r

    # Polar Gauss-Legendre integration over circular hard-body disk r in [0, R], theta in [0, 2pi]
    r_nodes = 0.5 * hard_body_radius_km * (_GL_R_X + 1.0)
    r_weights = 0.5 * hard_body_radius_km * _GL_R_W
    t_nodes = math.pi * (_GL_T_X + 1.0)
    t_weights = math.pi * _GL_T_W

    rr, tt = np.meshgrid(r_nodes, t_nodes, indexing="ij")
    ww = np.outer(r_weights, t_weights)
    dx = rr * np.cos(tt) - b_2d[0]
    dy = rr * np.sin(tt) - b_2d[1]

    quad = (
        inv_cov_2d[0, 0] * dx * dx
        + 2.0 * inv_cov_2d[0, 1] * dx * dy
        + inv_cov_2d[1, 1] * dy * dy
    )
    pdf = np.exp(-0.5 * quad) / (2.0 * math.pi * math.sqrt(det_2d))
    pc = float(np.sum(pdf * rr * ww))
    return float(max(0.0, min(1.0, pc)))


def assess_uncertainty(
    candidate: ConjunctionCandidate,
    rec_a: OrbitalElementRecord,
    rec_b: OrbitalElementRecord,
    run_start_utc: datetime,
    covariances: dict[int, CovarianceRecord] | None = None,
    stale_threshold_hours: float = DEFAULT_STALE_THRESHOLD_HOURS,
    leo_drag_altitude_km: float = DEFAULT_LEO_DRAG_ALTITUDE_KM,
    high_bstar_threshold: float = DEFAULT_HIGH_BSTAR_THRESHOLD,
    watchlist_norad_ids: set[int] | None = None,
) -> UncertaintyAssessment:
    """Assess conjunction uncertainty, enforcing strict COVARIANCE_AVAILABLE vs PROXY_ONLY."""
    start_utc = ensure_utc(run_start_utc)
    tca_utc = ensure_utc(candidate.tca_utc)

    age_a_h = abs((tca_utc - rec_a.epoch_utc).total_seconds()) / SECONDS_PER_HOUR
    age_b_h = abs((tca_utc - rec_b.epoch_utc).total_seconds()) / SECONDS_PER_HOUR
    max_age_h = max(age_a_h, age_b_h)
    horizon_h = max(0.0, (tca_utc - start_utc).total_seconds() / SECONDS_PER_HOUR)

    stale_flag = max_age_h > stale_threshold_hours
    drag_a = rec_a.perigee_km < leo_drag_altitude_km and abs(rec_a.bstar) >= high_bstar_threshold
    drag_b = rec_b.perigee_km < leo_drag_altitude_km and abs(rec_b.bstar) >= high_bstar_threshold
    drag_flag = drag_a or drag_b

    watch_hit = bool(
        watchlist_norad_ids
        and (
            rec_a.norad_id in watchlist_norad_ids
            or rec_b.norad_id in watchlist_norad_ids
        )
    )

    # Freshness / horizon heuristic (always explicitly labeled non-probabilistic)
    age_norm = min(max_age_h / 168.0, 1.0)
    horizon_norm = min(horizon_h / 168.0, 1.0)
    drag_ind = 1.0 if drag_flag else 0.0

    cov_map = covariances or {}
    cov_a = cov_map.get(rec_a.norad_id)
    cov_b = cov_map.get(rec_b.norad_id)

    rejected_reason: str | None = None
    if cov_a is not None and cov_b is not None:
        ra = np.asarray(candidate.position_a_km, dtype=np.float64)
        va = np.asarray(candidate.velocity_a_km_s, dtype=np.float64)
        rb = np.asarray(candidate.position_b_km, dtype=np.float64)
        vb = np.asarray(candidate.velocity_b_km_s, dtype=np.float64)

        ok_a, p_a, err_a = validate_covariance_matrix(cov_a, ra, va)
        ok_b, p_b, err_b = validate_covariance_matrix(cov_b, rb, vb)
        if ok_a and ok_b and p_a is not None and p_b is not None:
            hbr_m = cov_a.hard_body_radius_m + cov_b.hard_body_radius_m
            try:
                formal_pc = compute_foster_2d_pc(
                    ra, va, rb, vb, p_a, p_b, hard_body_radius_km=hbr_m / 1000.0
                )
                proxy_idx = float(min(1.0, max(0.0, 0.35 * age_norm + 0.25 * horizon_norm)))
                return UncertaintyAssessment(
                    uncertainty_mode=UncertaintyMode.COVARIANCE_AVAILABLE,
                    formal_pc=formal_pc,
                    proxy_uncertainty_index=proxy_idx,
                    element_age_hours_a=age_a_h,
                    element_age_hours_b=age_b_h,
                    max_element_age_hours=max_age_h,
                    propagation_horizon_hours=horizon_h,
                    quality_flags=QualityFlags(
                        stale_data_flag=stale_flag,
                        drag_sensitivity_flag=drag_flag,
                        covariance_available=True,
                        covariance_rejected_reason=None,
                        watchlist_hit=watch_hit,
                    ),
                    hard_body_radius_m=hbr_m,
                    caveat=(
                        "Foster 2D Pc computed from supplied validated position covariances "
                        "(advisory estimate only; subject to SGP4 nominal trajectory assumptions)."
                    ),
                )
            except Exception as exc:
                rejected_reason = f"Foster 2D Pc calculation failed: {exc}"
        else:
            rejected_reason = err_a or err_b
    elif cov_a is not None or cov_b is not None:
        rejected_reason = "Covariance provided for only one object; both objects required"

    proxy_idx = float(
        min(1.0, max(0.0, 0.55 * age_norm + 0.30 * horizon_norm + 0.15 * drag_ind))
    )
    return UncertaintyAssessment(
        uncertainty_mode=UncertaintyMode.PROXY_ONLY,
        formal_pc=None,
        proxy_uncertainty_index=proxy_idx,
        element_age_hours_a=age_a_h,
        element_age_hours_b=age_b_h,
        max_element_age_hours=max_age_h,
        propagation_horizon_hours=horizon_h,
        quality_flags=QualityFlags(
            stale_data_flag=stale_flag,
            drag_sensitivity_flag=drag_flag,
            covariance_available=False,
            covariance_rejected_reason=rejected_reason,
            watchlist_hit=watch_hit,
        ),
        hard_body_radius_m=None,
        caveat=(
            "PROXY_ONLY mode: valid covariance absent; formal Pc is intentionally withheld. "
            "proxy_uncertainty_index reflects data freshness, horizon, and drag sensitivity only."
        ),
    )
