"""Unit tests for strict COVARIANCE_AVAILABLE vs PROXY_ONLY enforcement and Foster 2D Pc."""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from pydantic import ValidationError

from orbitalguard_core.ingestion import parse_omm_json
from orbitalguard_core.schemas import (
    ConjunctionCandidate,
    CovarianceRecord,
    QualityFlags,
    RICMiss,
    UncertaintyAssessment,
    UncertaintyMode,
)
from orbitalguard_core.uncertainty import assess_uncertainty, compute_foster_2d_pc


def _sample_records(epoch_a: datetime, epoch_b: datetime, bstar_a: float = 0.0) -> tuple:
    payload = [
        {
            "OBJECT_NAME": "WATCH-SAT",
            "EPOCH": epoch_a.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "MEAN_MOTION": 15.2,
            "ECCENTRICITY": 0.001,
            "INCLINATION": 53.0,
            "RA_OF_ASC_NODE": 10.0,
            "ARG_OF_PERICENTER": 20.0,
            "MEAN_ANOMALY": 30.0,
            "NORAD_CAT_ID": 111111,
            "BSTAR": bstar_a,
            "OBJECT_TYPE": "PAYLOAD",
        },
        {
            "OBJECT_NAME": "DEBRIS-OBJ",
            "EPOCH": epoch_b.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "MEAN_MOTION": 15.2,
            "ECCENTRICITY": 0.001,
            "INCLINATION": 97.0,
            "RA_OF_ASC_NODE": 10.0,
            "ARG_OF_PERICENTER": 20.0,
            "MEAN_ANOMALY": 30.0,
            "NORAD_CAT_ID": 222222,
            "BSTAR": 0.0,
            "OBJECT_TYPE": "DEBRIS",
        },
    ]
    return tuple(parse_omm_json(json.dumps(payload)).records)


def _sample_candidate(tca: datetime) -> ConjunctionCandidate:
    return ConjunctionCandidate(
        object_a_norad_id=111111,
        object_b_norad_id=222222,
        object_a_name="WATCH-SAT",
        object_b_name="DEBRIS-OBJ",
        tca_utc=tca,
        miss_distance_km=0.0,
        relative_velocity_km_s=10.0,
        ric_miss=RICMiss(radial_km=0.0, in_track_km=0.0, cross_track_km=0.0),
        position_a_km=[6900.0, 0.0, 0.0],
        velocity_a_km_s=[0.0, 7.6, 0.0],
        position_b_km=[6900.0, 0.0, 0.0],
        velocity_b_km_s=[0.0, 0.0, 7.6],
    )


def test_proxy_only_never_fabricates_pc() -> None:
    t0 = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
    rec_a, rec_b = _sample_records(t0 - timedelta(hours=90), t0 - timedelta(hours=10), bstar_a=2e-4)
    cand = _sample_candidate(t0 + timedelta(hours=12))

    unc = assess_uncertainty(
        candidate=cand,
        rec_a=rec_a,
        rec_b=rec_b,
        run_start_utc=t0,
        covariances=None,
        watchlist_norad_ids={111111},
    )
    assert unc.uncertainty_mode == UncertaintyMode.PROXY_ONLY
    assert unc.formal_pc is None
    assert unc.quality_flags.stale_data_flag is True
    assert unc.quality_flags.drag_sensitivity_flag is True
    assert unc.quality_flags.covariance_available is False
    assert unc.quality_flags.watchlist_hit is True
    assert 0.0 <= unc.proxy_uncertainty_index <= 1.0

    # Schema invariant check: fabricating formal_pc in PROXY_ONLY mode raises ValidationError
    with pytest.raises(ValidationError, match="formal_pc MUST be None"):
        UncertaintyAssessment(
            uncertainty_mode=UncertaintyMode.PROXY_ONLY,
            formal_pc=1e-4,
            proxy_uncertainty_index=0.5,
            element_age_hours_a=10.0,
            element_age_hours_b=10.0,
            max_element_age_hours=10.0,
            propagation_horizon_hours=1.0,
            quality_flags=QualityFlags(
                stale_data_flag=False,
                drag_sensitivity_flag=False,
                covariance_available=False,
            ),
            caveat="test",
        )


def test_foster_2d_pc_matches_analytical_isotropic_case() -> None:
    # Combined sigma^2 = 0.01 km^2 (sigma = 0.1 km), miss = 0, HBR = 0.02 km
    # Exact analytical Pc = 1 - exp(-R^2 / (2 * sigma^2))
    cov_half = np.diag([0.005, 0.005, 0.005])
    r = np.array([7000.0, 0.0, 0.0])
    va = np.array([0.0, 7.5, 0.0])
    vb = np.array([0.0, 0.0, 7.5])
    hbr_km = 0.02

    pc = compute_foster_2d_pc(r, va, r, vb, cov_half, cov_half, hard_body_radius_km=hbr_km)
    expected = 1.0 - math.exp(-(hbr_km**2) / (2.0 * 0.01))
    assert math.isclose(pc, expected, rel_tol=1e-6)


def test_covariance_validation_and_bad_matrix_fallback() -> None:
    t0 = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
    rec_a, rec_b = _sample_records(t0, t0)
    cand = _sample_candidate(t0 + timedelta(hours=2))

    # Valid RTN covariances trigger COVARIANCE_AVAILABLE
    covs_valid = {
        111111: CovarianceRecord(
            norad_id=111111,
            epoch_utc=t0,
            reference_frame="RTN",
            matrix=[[0.005, 0.0, 0.0], [0.0, 0.01, 0.0], [0.0, 0.0, 0.005]],
            hard_body_radius_m=10.0,
        ),
        222222: CovarianceRecord(
            norad_id=222222,
            epoch_utc=t0,
            reference_frame="TEME",
            matrix=[[0.005, 0.0, 0.0], [0.0, 0.005, 0.0], [0.0, 0.0, 0.005]],
            hard_body_radius_m=10.0,
        ),
    }
    unc_ok = assess_uncertainty(cand, rec_a, rec_b, t0, covariances=covs_valid)
    assert unc_ok.uncertainty_mode == UncertaintyMode.COVARIANCE_AVAILABLE
    assert unc_ok.formal_pc is not None and 0.0 < unc_ok.formal_pc < 1.0

    # Non-positive-definite matrix falls back safely to PROXY_ONLY with formal_pc=None
    covs_bad = {
        111111: covs_valid[111111],
        222222: CovarianceRecord(
            norad_id=222222,
            epoch_utc=t0,
            reference_frame="TEME",
            matrix=[[0.01, 0.0, 0.0], [0.0, -0.02, 0.0], [0.0, 0.0, 0.01]],
            hard_body_radius_m=10.0,
        ),
    }
    unc_bad = assess_uncertainty(cand, rec_a, rec_b, t0, covariances=covs_bad)
    assert unc_bad.uncertainty_mode == UncertaintyMode.PROXY_ONLY
    assert unc_bad.formal_pc is None
    assert unc_bad.quality_flags.covariance_rejected_reason is not None
    assert "Cholesky" in unc_bad.quality_flags.covariance_rejected_reason
