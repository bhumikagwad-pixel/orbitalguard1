"""Determinism and fault-injection tests across the full pipeline."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from orbitalguard_core.ingestion import parse_omm_json
from orbitalguard_core.pipeline import run_screening_pipeline
from orbitalguard_core.schemas import CovarianceRecord, PrioritisationWeights


def test_pipeline_deterministic_across_reordered_inputs() -> None:
    epoch = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
    catalog_items = [
        {
            "OBJECT_NAME": "PRIMARY-A",
            "EPOCH": (epoch - timedelta(hours=80)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "MEAN_MOTION": 15.0,
            "ECCENTRICITY": 0.0001,
            "INCLINATION": 53.0,
            "RA_OF_ASC_NODE": 135.089145,
            "ARG_OF_PERICENTER": 0.0,
            "MEAN_ANOMALY": 257.978538,
            "NORAD_CAT_ID": 100001,
            "OBJECT_TYPE": "PAYLOAD",
        },
        {
            "OBJECT_NAME": "CROSSER-B",
            "EPOCH": epoch.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "MEAN_MOTION": 15.0,
            "ECCENTRICITY": 0.0001,
            "INCLINATION": 97.5,
            "RA_OF_ASC_NODE": 120.0,
            "ARG_OF_PERICENTER": 0.0,
            "MEAN_ANOMALY": 268.125,
            "NORAD_CAT_ID": 100002,
            "OBJECT_TYPE": "DEBRIS",
        },
        {
            "OBJECT_NAME": "DECAYED-FAULT",
            "EPOCH": epoch.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "MEAN_MOTION": 16.5,
            "ECCENTRICITY": 0.01,
            "INCLINATION": 45.0,
            "RA_OF_ASC_NODE": 10.0,
            "ARG_OF_PERICENTER": 20.0,
            "MEAN_ANOMALY": 30.0,
            "NORAD_CAT_ID": 100099,
            "BSTAR": 0.5,
            "MEAN_MOTION_DOT": 0.25,
        },
    ]

    res1 = parse_omm_json(json.dumps(catalog_items))
    res2 = parse_omm_json(json.dumps(list(reversed(catalog_items))))
    weights = PrioritisationWeights()
    start = epoch
    end = epoch + timedelta(hours=2)

    bad_covs = {
        100001: CovarianceRecord(
            norad_id=100001,
            epoch_utc=epoch,
            reference_frame="TEME",
            matrix=[[1.0, 0.0, 0.0], [0.0, -5.0, 0.0], [0.0, 0.0, 1.0]],
        )
    }

    out1 = run_screening_pipeline(
        res1.records,
        start,
        end,
        step_seconds=60,
        threshold_km=15.0,
        weights=weights,
        watchlist_norad_ids={100001},
        covariances=bad_covs,
    )
    out2 = run_screening_pipeline(
        res2.records,
        start,
        end,
        step_seconds=60,
        threshold_km=15.0,
        weights=weights,
        watchlist_norad_ids={100001},
        covariances=bad_covs,
    )

    assert len(out1.events) >= 1
    assert out1.uncertainty_mode_coverage == 1.0
    assert out1.explanation_coverage == 1.0
    assert [e.model_dump(mode="json") for e in out1.events] == [
        e.model_dump(mode="json") for e in out2.events
    ]
    assert [b.model_dump(mode="json") for b in out1.benchmarks] == [
        b.model_dump(mode="json") for b in out2.benchmarks
    ]
