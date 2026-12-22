"""Grounded Gemini AI Analyst Copilot service (strictly bound to deterministic outputs)."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from orbitalguard_api.config import get_settings
from orbitalguard_api.db.models import AnalysisRun, BenchmarkResult, ConjunctionEvent
from orbitalguard_core.constants import ADVISORY_NOTICE
from orbitalguard_core.propagation import build_geodetic_point
from orbitalguard_core.schemas import OrbitalElementRecord

_SYSTEM_PROMPT = f"""You are OrbitalGuard Copilot, an expert orbital safety & SSA triage analyst.
CRITICAL SCIENTIFIC GUARDRAILS — NEVER VIOLATE:
1. If an event has uncertainty_mode == "PROXY_ONLY" or formal_pc is null, NEVER invent,
   estimate, or quote a Probability of Collision (Pc). State clearly that formal Pc is
   withheld in PROXY_ONLY mode and explain using element age, propagation horizon,
   miss distance, relative speed, and drag sensitivity.
2. Only quote exact numbers provided in the JSON context (miss distance, velocity,
   priority score, factor points, formal Pc when COVARIANCE_AVAILABLE, and overhead
   country/ocean).
3. Never issue autonomous maneuver commands. Frame all recommendations as follow-up
   observation or human analyst review.
4. End or tag every brief with: "{ADVISORY_NOTICE}"
Keep answers crisp, structured, and under 220 words."""


def _call_gemini(prompt: str) -> tuple[str, str]:
    settings = get_settings()
    if not settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured on the backend")

    model = settings.gemini_model
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent"
    )
    payload = {
        "system_instruction": {"parts": [{"text": _SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 650},
    }
    resp = httpx.post(
        url,
        params={"key": settings.gemini_api_key},
        json=payload,
        timeout=25.0,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Gemini API error ({resp.status_code}): {resp.text[:300]}")

    data = resp.json()
    candidates = data.get("candidates") or []
    if not candidates:
        raise RuntimeError("Gemini API returned no candidates")
    parts = ((candidates[0].get("content") or {}).get("parts")) or []
    text = "".join(
        str(p.get("text", "")) for p in parts if not p.get("thought")
    ).strip()
    if not text:
        text = "".join(str(p.get("text", "")) for p in parts).strip()
    if not text:
        raise RuntimeError("Gemini API returned empty response text")
    return text, model


def generate_run_brief(db: Session, run_id: uuid.UUID) -> dict[str, Any]:
    """Generate a grounded shift-handoff triage brief for a completed screening run."""
    run = db.scalar(
        select(AnalysisRun)
        .options(joinedload(AnalysisRun.source))
        .where(AnalysisRun.id == run_id)
    )
    if run is None:
        raise ValueError(f"AnalysisRun {run_id} not found")

    events = list(
        db.scalars(
            select(ConjunctionEvent)
            .options(
                joinedload(ConjunctionEvent.object_a),
                joinedload(ConjunctionEvent.object_b),
                joinedload(ConjunctionEvent.assessment),
            )
            .where(ConjunctionEvent.run_id == run_id)
        ).all()
    )
    events.sort(key=lambda e: e.assessment.priority_rank if e.assessment else 999999)

    benches = db.scalars(
        select(BenchmarkResult).where(BenchmarkResult.run_id == run_id)
    ).all()

    top_events_ctx = []
    for ev in events[:5]:
        ass = ev.assessment
        if ass is None:
            continue
        top_events_ctx.append(
            {
                "rank": ass.priority_rank,
                "pair": f"{ev.object_a.name} ({ev.object_a.norad_id}) vs "
                f"{ev.object_b.name} ({ev.object_b.norad_id})",
                "tca_utc": ev.tca_utc.isoformat(),
                "miss_distance_km": round(ev.miss_distance_km, 3),
                "relative_velocity_km_s": round(ev.relative_velocity_km_s, 2),
                "uncertainty_mode": ass.uncertainty_mode,
                "formal_pc": ass.formal_pc,
                "priority_score": round(ass.priority_score, 2),
                "quality_flags": ass.quality_flags,
                "max_element_age_hours": round(ass.max_element_age_hours, 1),
            }
        )

    context = {
        "run_id": str(run.id),
        "source_name": run.source.source_name if run.source else None,
        "window_utc": f"{run.start_time_utc.isoformat()} -> {run.end_time_utc.isoformat()}",
        "threshold_km": run.threshold_km,
        "total_events": len(events),
        "top_events": top_events_ctx,
        "benchmarks": [
            {"baseline": b.baseline_name, "metrics": b.metrics_json} for b in benches
        ],
    }
    prompt = (
        "Write an executive operator shift-handoff triage brief summarizing the top priority "
        "conjunctions, uncertainty caveats (PROXY_ONLY vs COVARIANCE_AVAILABLE), and which "
        "stale-TLE events warrant follow-up tracking.\n\n"
        f"RUN_DATA_JSON:\n{json.dumps(context, indent=2)}"
    )
    answer, model = _call_gemini(prompt)
    return {
        "run_id": str(run_id),
        "model": model,
        "brief": answer,
        "advisory_notice": ADVISORY_NOTICE,
    }


def answer_event_question(
    db: Session,
    event_id: uuid.UUID,
    question: str,
) -> dict[str, Any]:
    """Answer an operator question strictly grounded in one conjunction event's telemetry."""
    ev = db.scalar(
        select(ConjunctionEvent)
        .options(
            joinedload(ConjunctionEvent.object_a),
            joinedload(ConjunctionEvent.object_b),
            joinedload(ConjunctionEvent.element_a),
            joinedload(ConjunctionEvent.element_b),
            joinedload(ConjunctionEvent.assessment),
        )
        .where(ConjunctionEvent.id == event_id)
    )
    if ev is None or ev.assessment is None:
        raise ValueError(f"ConjunctionEvent {event_id} not found")

    ass = ev.assessment
    rec_a = OrbitalElementRecord.model_validate(ev.element_a.normalized_record)
    from orbitalguard_core.propagation import build_satrec, propagate_single

    _, ra_tca, _ = propagate_single(build_satrec(rec_a), ev.tca_utc)
    geo = build_geodetic_point(ra_tca, ev.tca_utc)

    context = {
        "event_id": str(ev.id),
        "pair": f"{ev.object_a.name} ({ev.object_a.norad_id}) vs "
        f"{ev.object_b.name} ({ev.object_b.norad_id})",
        "tca_utc": ev.tca_utc.isoformat(),
        "miss_distance_km": round(ev.miss_distance_km, 4),
        "relative_velocity_km_s": round(ev.relative_velocity_km_s, 3),
        "ric_miss_km": ev.ric_miss_json,
        "overhead_location": geo.model_dump(mode="json"),
        "uncertainty_mode": ass.uncertainty_mode,
        "formal_pc": ass.formal_pc,
        "proxy_uncertainty_index": round(ass.proxy_uncertainty_index, 3),
        "max_element_age_hours": round(ass.max_element_age_hours, 1),
        "quality_flags": ass.quality_flags,
        "priority_score": round(ass.priority_score, 2),
        "priority_rank": ass.priority_rank,
        "factor_breakdown": ass.factor_breakdown,
        "explanation_text": ass.explanation_text,
    }
    prompt = (
        f"Operator Question: {question.strip()}\n\n"
        f"EVENT_TELEMETRY_JSON:\n{json.dumps(context, indent=2)}"
    )
    answer, model = _call_gemini(prompt)
    return {
        "event_id": str(event_id),
        "model": model,
        "question": question,
        "answer": answer,
        "advisory_notice": ADVISORY_NOTICE,
    }
