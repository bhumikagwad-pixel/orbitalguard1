"""Explainable multi-factor observation-prioritisation scorer with exact reconciliation."""

from __future__ import annotations

from orbitalguard_core.constants import ADVISORY_NOTICE, DEFAULT_SCREENING_THRESHOLD_KM
from orbitalguard_core.schemas import (
    AssessedConjunctionEvent,
    ConjunctionCandidate,
    FactorContribution,
    ObjectType,
    OrbitalElementRecord,
    PrioritisationWeights,
    PriorityAssessment,
    UncertaintyAssessment,
    UncertaintyMode,
)


def canonical_event_key(candidate: ConjunctionCandidate) -> str:
    """Build deterministic canonical key for an event across baselines and replays."""
    tca_iso = candidate.tca_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return f"{candidate.object_a_norad_id}-{candidate.object_b_norad_id}@{tca_iso}"


def _clip01(value: float) -> float:
    return float(max(0.0, min(1.0, value)))


def _asset_criticality_factor(
    rec_a: OrbitalElementRecord,
    rec_b: OrbitalElementRecord,
    watchlist_norad_ids: set[int] | None,
) -> tuple[float, str]:
    if watchlist_norad_ids and (
        rec_a.norad_id in watchlist_norad_ids or rec_b.norad_id in watchlist_norad_ids
    ):
        return 1.0, "watchlist"
    if rec_a.object_type == ObjectType.PAYLOAD or rec_b.object_type == ObjectType.PAYLOAD:
        return 0.5, "active_payload"
    return 0.2, "debris_or_unknown"


def _build_explanation(
    candidate: ConjunctionCandidate,
    uncertainty: UncertaintyAssessment,
    breakdown: list[FactorContribution],
) -> str:
    ordered = sorted(breakdown, key=lambda c: c.contribution_points, reverse=True)
    top_labels: list[str] = []
    human_names = {
        "miss_distance": f"close miss distance ({candidate.miss_distance_km:.2f} km)",
        "relative_velocity": f"high relative speed ({candidate.relative_velocity_km_s:.2f} km/s)",
        "element_age": f"stale orbital elements ({uncertainty.max_element_age_hours:.1f}h age)",
        "propagation_horizon": (
            f"near-term TCA ({uncertainty.propagation_horizon_hours:.1f}h horizon)"
        ),
        "covariance_missing": "missing covariance (PROXY_ONLY)",
        "asset_criticality": "high asset criticality",
    }
    for item in ordered[:3]:
        if item.contribution_points > 0.0:
            label = human_names.get(item.factor_name, item.factor_name)
            top_labels.append(f"{label} [+{item.contribution_points:.1f} pts]")

    drivers = "; ".join(top_labels) if top_labels else "nominal baseline factors"
    caveats: list[str] = []
    if uncertainty.uncertainty_mode == UncertaintyMode.PROXY_ONLY:
        caveats.append("PROXY_ONLY (formal Pc withheld)")
    else:
        caveats.append(f"COVARIANCE_AVAILABLE (Pc={uncertainty.formal_pc:.2e})")
    if uncertainty.quality_flags.stale_data_flag:
        caveats.append("stale-TLE tracking urgency")
    if uncertainty.quality_flags.drag_sensitivity_flag:
        caveats.append("LEO drag sensitivity")
    return f"Prioritised for follow-up driven by {drivers}. Caveats: {', '.join(caveats)}."


def score_single_event(
    candidate: ConjunctionCandidate,
    uncertainty: UncertaintyAssessment,
    rec_a: OrbitalElementRecord,
    rec_b: OrbitalElementRecord,
    weights: PrioritisationWeights | None = None,
    threshold_km: float = DEFAULT_SCREENING_THRESHOLD_KM,
    max_horizon_hours: float = 168.0,
    watchlist_norad_ids: set[int] | None = None,
    priority_rank: int = 1,
) -> PriorityAssessment:
    """Compute explainable priority score in [0, 100] with reconciled contributions."""
    w = (weights or PrioritisationWeights()).normalized()
    safe_thresh = max(threshold_km, 1e-6)
    safe_horizon = max(max_horizon_hours, 1e-6)

    f_dist = 1.0 - _clip01(candidate.miss_distance_km / safe_thresh)
    f_vel = _clip01(candidate.relative_velocity_km_s / 15.0)
    f_age = _clip01(uncertainty.max_element_age_hours / 168.0)
    f_hor = 1.0 - _clip01(uncertainty.propagation_horizon_hours / safe_horizon)
    f_cov = 1.0 if uncertainty.uncertainty_mode == UncertaintyMode.PROXY_ONLY else 0.0
    f_asset, asset_label = _asset_criticality_factor(rec_a, rec_b, watchlist_norad_ids)

    raw_factors: list[tuple[str, float | bool | str, float, float]] = [
        ("miss_distance", round(candidate.miss_distance_km, 6), f_dist, w.miss_distance),
        (
            "relative_velocity",
            round(candidate.relative_velocity_km_s, 6),
            f_vel,
            w.relative_velocity,
        ),
        ("element_age", round(uncertainty.max_element_age_hours, 4), f_age, w.element_age),
        (
            "propagation_horizon",
            round(uncertainty.propagation_horizon_hours, 4),
            f_hor,
            w.propagation_horizon,
        ),
        (
            "covariance_missing",
            uncertainty.uncertainty_mode == UncertaintyMode.PROXY_ONLY,
            f_cov,
            w.covariance_missing,
        ),
        ("asset_criticality", asset_label, f_asset, w.asset_criticality),
    ]

    breakdown: list[FactorContribution] = []
    for name, raw_val, norm_val, weight in raw_factors:
        contrib = 100.0 * weight * norm_val
        breakdown.append(
            FactorContribution(
                factor_name=name,
                raw_value=raw_val,
                normalized_value=norm_val,
                weight=weight,
                contribution_points=contrib,
            )
        )

    total_score = float(min(100.0, max(0.0, sum(c.contribution_points for c in breakdown))))
    explanation = _build_explanation(candidate, uncertainty, breakdown)
    return PriorityAssessment(
        priority_score=total_score,
        priority_rank=priority_rank,
        factor_breakdown=breakdown,
        explanation_text=explanation,
    )


def prioritise_events(
    items: list[
        tuple[
            ConjunctionCandidate,
            UncertaintyAssessment,
            OrbitalElementRecord,
            OrbitalElementRecord,
        ]
    ],
    weights: PrioritisationWeights | None = None,
    threshold_km: float = DEFAULT_SCREENING_THRESHOLD_KM,
    max_horizon_hours: float = 168.0,
    watchlist_norad_ids: set[int] | None = None,
) -> list[AssessedConjunctionEvent]:
    """Score, rank deterministically, and bundle all assessed conjunction events."""
    scored: list[tuple[ConjunctionCandidate, UncertaintyAssessment, PriorityAssessment]] = []
    for candidate, uncertainty, rec_a, rec_b in items:
        prio = score_single_event(
            candidate=candidate,
            uncertainty=uncertainty,
            rec_a=rec_a,
            rec_b=rec_b,
            weights=weights,
            threshold_km=threshold_km,
            max_horizon_hours=max_horizon_hours,
            watchlist_norad_ids=watchlist_norad_ids,
        )
        scored.append((candidate, uncertainty, prio))

    scored.sort(
        key=lambda tup: (
            -tup[2].priority_score,
            tup[0].miss_distance_km,
            tup[0].tca_utc,
            tup[0].object_a_norad_id,
            tup[0].object_b_norad_id,
        )
    )

    assessed: list[AssessedConjunctionEvent] = []
    for rank, (candidate, uncertainty, prio) in enumerate(scored, start=1):
        ranked_prio = prio.model_copy(update={"priority_rank": rank})
        assessed.append(
            AssessedConjunctionEvent(
                event_key=canonical_event_key(candidate),
                candidate=candidate,
                uncertainty=uncertainty,
                priority=ranked_prio,
                advisory_notice=ADVISORY_NOTICE,
            )
        )
    return assessed
