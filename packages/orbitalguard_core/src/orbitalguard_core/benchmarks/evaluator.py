"""Controlled 3-way baseline comparison on identical conjunction candidate sets."""

from __future__ import annotations

import math

from scipy.stats import spearmanr

from orbitalguard_core.schemas import AssessedConjunctionEvent, BaselineComparisonMetrics


def _rule_tier(miss_distance_km: float) -> int:
    if miss_distance_km < 2.0:
        return 0  # Critical
    if miss_distance_km < 5.0:
        return 1  # High
    if miss_distance_km <= 10.0:
        return 2  # Medium
    return 3  # Low


def _spearman_against_proposed(
    keys: list[str],
    proposed_rank_map: dict[str, int],
    baseline_rank_map: dict[str, int],
) -> tuple[float | None, float | None]:
    if len(keys) < 2:
        return (1.0, 0.0) if keys else (None, None)
    r_prop = [proposed_rank_map[k] for k in keys]
    r_base = [baseline_rank_map[k] for k in keys]
    rho, p_val = spearmanr(r_prop, r_base)
    rho_f = None if math.isnan(float(rho)) else float(rho)
    p_f = None if math.isnan(float(p_val)) else float(p_val)
    return rho_f, p_f


def evaluate_baselines(
    events: list[AssessedConjunctionEvent],
    k_values: tuple[int, ...] = (5, 10, 20),
    high_uncertainty_threshold: float = 0.5,
) -> list[BaselineComparisonMetrics]:
    """Compare distance_only, rule_based, and orbitalguard_proposed on identical events."""
    if not events:
        return [
            BaselineComparisonMetrics(
                baseline_name=name,
                spearman_vs_proposed=None,
                spearman_p_value=None,
                top_k_overlap={k: 0 for k in k_values},
                top_k_stale_promoted={k: 0 for k in k_values},
                top_k_high_uncertainty_promoted={k: 0 for k in k_values},
                rank_map={},
            )
            for name in ("distance_only", "rule_based", "orbitalguard_proposed")
        ]

    event_by_key = {ev.event_key: ev for ev in events}

    proposed_sorted = sorted(events, key=lambda e: e.priority.priority_rank)
    distance_sorted = sorted(
        events,
        key=lambda e: (
            e.candidate.miss_distance_km,
            e.candidate.tca_utc,
            e.candidate.object_a_norad_id,
            e.candidate.object_b_norad_id,
        ),
    )
    rule_sorted = sorted(
        events,
        key=lambda e: (
            _rule_tier(e.candidate.miss_distance_km),
            -e.candidate.relative_velocity_km_s,
            e.candidate.miss_distance_km,
            e.candidate.tca_utc,
            e.candidate.object_a_norad_id,
            e.candidate.object_b_norad_id,
        ),
    )

    ordered_methods: dict[str, list[AssessedConjunctionEvent]] = {
        "distance_only": distance_sorted,
        "rule_based": rule_sorted,
        "orbitalguard_proposed": proposed_sorted,
    }
    proposed_rank_map = {ev.event_key: idx for idx, ev in enumerate(proposed_sorted, start=1)}
    all_keys = [ev.event_key for ev in proposed_sorted]

    results: list[BaselineComparisonMetrics] = []
    for method_name, ranked_list in ordered_methods.items():
        rank_map = {ev.event_key: idx for idx, ev in enumerate(ranked_list, start=1)}
        rho, p_val = _spearman_against_proposed(all_keys, proposed_rank_map, rank_map)

        top_k_overlap: dict[int, int] = {}
        top_k_stale: dict[int, int] = {}
        top_k_high_unc: dict[int, int] = {}

        for k in k_values:
            proposed_top = {ev.event_key for ev in proposed_sorted[:k]}
            method_top = [ev.event_key for ev in ranked_list[:k]]
            top_k_overlap[k] = len(proposed_top.intersection(method_top))
            top_k_stale[k] = sum(
                1
                for key in method_top
                if event_by_key[key].uncertainty.quality_flags.stale_data_flag
            )
            top_k_high_unc[k] = sum(
                1
                for key in method_top
                if event_by_key[key].uncertainty.proxy_uncertainty_index
                >= high_uncertainty_threshold
            )

        results.append(
            BaselineComparisonMetrics(
                baseline_name=method_name,
                spearman_vs_proposed=rho,
                spearman_p_value=p_val,
                top_k_overlap=top_k_overlap,
                top_k_stale_promoted=top_k_stale,
                top_k_high_uncertainty_promoted=top_k_high_unc,
                rank_map=rank_map,
            )
        )
    return results
