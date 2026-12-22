"""Synthetic geometry validation suite (mandatory accuracy & recall gate)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import numpy as np

from orbitalguard_core.ingestion import parse_omm_json
from orbitalguard_core.propagation import build_satrec, propagate_single
from orbitalguard_core.screening import compute_ric_miss, screen_conjunctions


def _make_omm(
    norad_id: int,
    name: str,
    epoch: datetime,
    mean_motion: float,
    inclination: float,
    raan: float,
    mean_anomaly: float,
    eccentricity: float = 0.0001,
    argp: float = 0.0,
) -> dict[str, object]:
    return {
        "OBJECT_NAME": name,
        "EPOCH": epoch.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "MEAN_MOTION": mean_motion,
        "ECCENTRICITY": eccentricity,
        "INCLINATION": inclination,
        "RA_OF_ASC_NODE": raan,
        "ARG_OF_PERICENTER": argp,
        "MEAN_ANOMALY": mean_anomaly,
        "NORAD_CAT_ID": norad_id,
        "BSTAR": 0.0,
    }


def _dense_ground_truth_min(
    rec_a_dict: dict[str, object],
    rec_b_dict: dict[str, object],
    start: datetime,
    end: datetime,
) -> tuple[datetime, float]:
    recs = parse_omm_json(json.dumps([rec_a_dict, rec_b_dict])).records
    sat_a = build_satrec(recs[0])
    sat_b = build_satrec(recs[1])

    # Coarse 1s scan followed by 0.01s refinement around minimum
    total_s = int((end - start).total_seconds())
    best_t = 0.0
    best_d = float("inf")
    for sec in range(0, total_s + 1):
        dt = start + timedelta(seconds=sec)
        _, ra, _ = propagate_single(sat_a, dt)
        _, rb, _ = propagate_single(sat_b, dt)
        d = float(np.linalg.norm(ra - rb))
        if d < best_d:
            best_d = d
            best_t = float(sec)

    fine_grid = np.linspace(max(0.0, best_t - 2.0), min(float(total_s), best_t + 2.0), 401)
    for t in fine_grid:
        dt = start + timedelta(seconds=float(t))
        _, ra, _ = propagate_single(sat_a, dt)
        _, rb, _ = propagate_single(sat_b, dt)
        d = float(np.linalg.norm(ra - rb))
        if d < best_d:
            best_d = d
            best_t = float(t)

    return start + timedelta(seconds=best_t), best_d


def test_synthetic_crossing_and_non_intersecting_orbits() -> None:
    epoch = datetime(2026, 12, 7, 12, 0, 0, tzinfo=UTC)
    # Pair (100001, 100002): crossing inclined orbits reaching ascending node at ~T0+24m30s
    # Phased at 268.125 deg -> 24.5 min (non-multiple of 60s to stress sub-step TCA refinement)
    sat1 = _make_omm(
        norad_id=100001,
        name="INJECTED-PRIMARY",
        epoch=epoch,
        mean_motion=15.0,
        inclination=53.0,
        raan=120.250216,
        mean_anomaly=267.949204,
    )
    sat2 = _make_omm(
        norad_id=100002,
        name="INJECTED-CROSSER",
        epoch=epoch,
        mean_motion=15.0,
        inclination=97.5,
        raan=120.0,
        mean_anomaly=268.125,
    )
    # Non-intersecting pair 1: phased 180 deg away in same shell (separated by ~13,700 km)
    sat3 = _make_omm(
        norad_id=100003,
        name="SEPARATED-ANTIPODAL",
        epoch=epoch,
        mean_motion=15.0,
        inclination=53.0,
        raan=120.0,
        mean_anomaly=88.125,
    )
    # Non-intersecting pair 2: higher altitude shell (~800 km vs ~560 km -> filtered by Stage 1)
    sat4 = _make_omm(
        norad_id=100004,
        name="SEPARATED-ALTITUDE-SHELL",
        epoch=epoch,
        mean_motion=14.28,
        inclination=53.0,
        raan=120.0,
        mean_anomaly=268.125,
    )

    ingested = parse_omm_json(json.dumps([sat1, sat2, sat3, sat4]))
    assert ingested.accepted_count == 4

    start = epoch
    end = epoch + timedelta(minutes=45)
    gt_tca, gt_miss = _dense_ground_truth_min(sat1, sat2, start, end)
    assert gt_miss < 5.0

    # Screen with coarse step=60s and threshold=15 km
    events, _ = screen_conjunctions(
        records=ingested.records,
        start_time_utc=start,
        end_time_utc=end,
        threshold_km=15.0,
        step_seconds=60,
    )

    # 100% recall on injected conjunction, 0 false positives on separated pairs
    assert len(events) == 1
    ev = events[0]
    assert (ev.object_a_norad_id, ev.object_b_norad_id) == (100001, 100002)

    tca_err_s = abs((ev.tca_utc - gt_tca).total_seconds())
    miss_err_km = abs(ev.miss_distance_km - gt_miss)
    assert tca_err_s < 0.5, f"TCA error {tca_err_s}s exceeded 0.5s"
    assert miss_err_km < 0.05, f"Miss error {miss_err_km} km exceeded 0.05 km"
    assert ev.relative_velocity_km_s > 5.0

    # Verify RIC vector magnitude matches scalar miss distance
    ric_norm = float(
        np.linalg.norm(
            [ev.ric_miss.radial_km, ev.ric_miss.in_track_km, ev.ric_miss.cross_track_km]
        )
    )
    assert np.isclose(ric_norm, ev.miss_distance_km, atol=1e-9)

    # Direct compute_ric_miss unit consistency check
    ric_direct = compute_ric_miss(
        np.asarray(ev.position_a_km),
        np.asarray(ev.velocity_a_km_s),
        np.asarray(ev.position_b_km),
    )
    assert np.isclose(ric_direct.radial_km, ev.ric_miss.radial_km, atol=1e-9)
