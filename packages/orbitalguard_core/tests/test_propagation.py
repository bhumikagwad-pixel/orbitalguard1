"""Unit tests for vectorized SGP4 propagation, frame transforms, and decayed-orbit handling."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import numpy as np

from orbitalguard_core.constants import EARTH_RADIUS_KM
from orbitalguard_core.ingestion import parse_omm_json, parse_tle, tle_checksum
from orbitalguard_core.propagation import (
    build_satrec,
    build_time_grid,
    propagate_batch,
    propagate_single,
    teme_to_ecef,
)


def _with_chk(line: str) -> str:
    p = line[:68].ljust(68)
    return f"{p}{tle_checksum(p)}"


def test_vectorized_propagation_mixed_tle_and_6digit_omm() -> None:
    tle_l1 = _with_chk("1 25544U 98067A   26341.00000000  .00016717  00000-0  10270-3 0  9000")
    tle_l2 = _with_chk("2 25544  51.6416 247.4627 0006703 130.5360 325.0288 15.49815351480000")
    tle_res = parse_tle(f"ISS\n{tle_l1}\n{tle_l2}")

    omm_res = parse_omm_json(
        json.dumps(
            [
                {
                    "OBJECT_NAME": "STARLINK-600001",
                    "EPOCH": "2026-12-07T00:00:00Z",
                    "MEAN_MOTION": 15.10,
                    "ECCENTRICITY": 0.0002,
                    "INCLINATION": 53.0,
                    "RA_OF_ASC_NODE": 100.0,
                    "ARG_OF_PERICENTER": 0.0,
                    "MEAN_ANOMALY": 45.0,
                    "NORAD_CAT_ID": 600001,
                    "BSTAR": 0.0001,
                }
            ]
        )
    )
    records = [*tle_res.records, *omm_res.records]
    start = datetime(2026, 12, 7, 0, 0, tzinfo=UTC)
    end = start + timedelta(minutes=30)

    batch = propagate_batch(records, start, end, step_seconds=60)
    assert batch.positions_km.shape == (2, 31, 3)
    assert batch.velocities_km_s.shape == (2, 31, 3)
    assert bool(np.all(batch.valid_mask))
    assert batch.failed_objects == {}

    radii = np.linalg.norm(batch.positions_km, axis=-1)
    assert np.all(radii > EARTH_RADIUS_KM + 300.0)
    assert np.all(radii < EARTH_RADIUS_KM + 700.0)
    speeds = np.linalg.norm(batch.velocities_km_s, axis=-1)
    assert np.all((speeds > 7.0) & (speeds < 8.2))


def test_decayed_orbit_is_flagged_without_crashing_batch() -> None:
    nominal = parse_omm_json(
        json.dumps(
            [
                {
                    "OBJECT_NAME": "HEALTHY-SAT",
                    "EPOCH": "2026-12-07T00:00:00Z",
                    "MEAN_MOTION": 15.0,
                    "ECCENTRICITY": 0.001,
                    "INCLINATION": 53.0,
                    "RA_OF_ASC_NODE": 10.0,
                    "ARG_OF_PERICENTER": 20.0,
                    "MEAN_ANOMALY": 30.0,
                    "NORAD_CAT_ID": 100001,
                },
                {
                    "OBJECT_NAME": "DECAYED-DEBRIS",
                    "EPOCH": "2026-12-07T00:00:00Z",
                    "MEAN_MOTION": 16.5,
                    "ECCENTRICITY": 0.01,
                    "INCLINATION": 45.0,
                    "RA_OF_ASC_NODE": 10.0,
                    "ARG_OF_PERICENTER": 20.0,
                    "MEAN_ANOMALY": 30.0,
                    "NORAD_CAT_ID": 100002,
                    "BSTAR": 0.5,
                    "MEAN_MOTION_DOT": 0.2,
                },
            ]
        )
    )
    start = datetime(2026, 12, 7, 0, 0, tzinfo=UTC)
    end = start + timedelta(days=30)
    batch = propagate_batch(nominal.records, start, end, step_seconds=3600)

    assert bool(np.all(batch.valid_mask[0]))
    assert not bool(np.all(batch.valid_mask[1]))
    assert 100002 in batch.failed_objects
    assert 100001 not in batch.failed_objects


def test_single_propagation_matches_batch_and_teme_to_ecef() -> None:
    rec = parse_omm_json(
        json.dumps(
            [
                {
                    "OBJECT_NAME": "REF-SAT",
                    "EPOCH": "2026-12-07T00:00:00Z",
                    "MEAN_MOTION": 15.0,
                    "ECCENTRICITY": 0.001,
                    "INCLINATION": 53.0,
                    "RA_OF_ASC_NODE": 10.0,
                    "ARG_OF_PERICENTER": 20.0,
                    "MEAN_ANOMALY": 30.0,
                    "NORAD_CAT_ID": 444444,
                }
            ]
        )
    ).records[0]

    start = datetime(2026, 12, 7, 1, 0, tzinfo=UTC)
    end = start + timedelta(minutes=10)
    batch = propagate_batch([rec], start, end, step_seconds=300)
    sat = build_satrec(rec)
    err, r_single, v_single = propagate_single(sat, start)
    assert err == 0
    assert np.allclose(r_single, batch.positions_km[0, 0], atol=1e-9)
    assert np.allclose(v_single, batch.velocities_km_s[0, 0], atol=1e-9)

    r_ecef, v_ecef = teme_to_ecef(r_single, v_single, start)
    assert np.isclose(np.linalg.norm(r_ecef), np.linalg.norm(r_single), rtol=1e-12)
    assert v_ecef is not None and v_ecef.shape == (3,)
    times, jd, fr = build_time_grid(start, end, step_seconds=300)
    assert len(times) == 3 and jd.shape == (3,) and fr.shape == (3,)
