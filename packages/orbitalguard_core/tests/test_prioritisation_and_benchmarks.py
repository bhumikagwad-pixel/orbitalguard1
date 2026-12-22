"""Unit tests for explainable prioritisation reconciliation and 3-way benchmarks."""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime, timedelta

from orbitalguard_core.benchmarks import evaluate_baselines
from orbitalguard_core.ingestion import parse_omm_json
from orbitalguard_core.prioritisation import prioritise_events
from orbitalguard_core.schemas import ConjunctionCandidate, PrioritisationWeights, RICMiss
from orbitalguard_core.uncertainty import assess_uncertainty


def _build_record(norad_id: int, epoch: datetime, obj_type: str = "PAYLOAD"):
    return parse_omm_json(
        json.dumps(
            [
                {
                    "OBJECT_NAME": f"OBJ-{norad_id}",
                    "EPOCH": epoch.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "MEAN_MOTION": 15.1,
                    "ECCENTRICITY": 0.001,
                    "INCLINATION": 53.0,
                    "RA_OF_ASC_NODE": 10.0,
                    "ARG_OF_PERICENTER": 20.0,
                    "MEAN_ANOMALY": 30.0,
                    "NORAD_CAT_ID": norad_id,
                    "OBJECT_TYPE": obj_type,
                }
            ]
        )
    ).records[0]


def test_factor_reconciliation_and_benchmark_promotion() -> None:
    t0 = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
    watchlist = {100001}

    # Event 100001-200001 has larger miss (3.5 km) than 100002-200002 (1.8 km)
    # but is on the watchlist with stale 120h elements & high speed -> promoted by OrbitalGuard
    specs = [
        (100001, 200001, 3.5, 14.2, 120.0, 4.0, "PAYLOAD"),
        (100002, 200002, 1.8, 3.0, 6.0, 36.0, "DEBRIS"),
        (100003, 200003, 4.5, 11.0, 96.0, 8.0, "PAYLOAD"),
        (100004, 200004, 2.2, 5.5, 12.0, 24.0, "DEBRIS"),
        (100005, 200005, 6.0, 12.5, 100.0, 6.0, "DEBRIS"),
        (100006, 200006, 8.5, 4.0, 8.0, 40.0, "DEBRIS"),
    ]

    items = []
    for a_id, b_id, miss_km, rel_vel, age_h, hor_h, a_type in specs:
        rec_a = _build_record(a_id, t0 - timedelta(hours=age_h), obj_type=a_type)
        rec_b = _build_record(b_id, t0 - timedelta(hours=6.0), obj_type="DEBRIS")
        tca = t0 + timedelta(hours=hor_h)
        cand = ConjunctionCandidate(
            object_a_norad_id=a_id,
            object_b_norad_id=b_id,
            object_a_name=rec_a.object_name,
            object_b_name=rec_b.object_name,
            tca_utc=tca,
            miss_distance_km=miss_km,
            relative_velocity_km_s=rel_vel,
            ric_miss=RICMiss(radial_km=miss_km, in_track_km=0.0, cross_track_km=0.0),
            position_a_km=[6900.0, 0.0, 0.0],
            velocity_a_km_s=[0.0, 7.6, 0.0],
            position_b_km=[6900.0 + miss_km, 0.0, 0.0],
            velocity_b_km_s=[0.0, 7.6 - rel_vel, 0.0],
        )
        unc = assess_uncertainty(cand, rec_a, rec_b, t0, watchlist_norad_ids=watchlist)
        items.append((cand, unc, rec_a, rec_b))

    weights = PrioritisationWeights(
        miss_distance=0.30,
        relative_velocity=0.15,
        element_age=0.25,
        propagation_horizon=0.10,
        covariance_missing=0.05,
        asset_criticality=0.15,
    )
    assessed = prioritise_events(
        items,
        weights=weights,
        threshold_km=10.0,
        max_horizon_hours=48.0,
        watchlist_norad_ids=watchlist,
    )

    assert len(assessed) == 6
    assert [ev.priority.priority_rank for ev in assessed] == [1, 2, 3, 4, 5, 6]
    # Exact reconciliation check on every single event
    for ev in assessed:
        contrib_sum = sum(c.contribution_points for c in ev.priority.factor_breakdown)
        assert math.isclose(contrib_sum, ev.priority.priority_score, abs_tol=1e-9)
        assert "PROXY_ONLY" in ev.priority.explanation_text

    # Watched stale event should outrank un-watched debris event
    assert assessed[0].candidate.object_a_norad_id == 100001

    benchmarks = evaluate_baselines(assessed, k_values=(3, 5))
    by_name = {b.baseline_name: b for b in benchmarks}
    assert set(by_name.keys()) == {"distance_only", "rule_based", "orbitalguard_proposed"}
    assert by_name["orbitalguard_proposed"].spearman_vs_proposed == 1.0
    assert (
        by_name["orbitalguard_proposed"].top_k_stale_promoted[3]
        >= by_name["distance_only"].top_k_stale_promoted[3]
    )
