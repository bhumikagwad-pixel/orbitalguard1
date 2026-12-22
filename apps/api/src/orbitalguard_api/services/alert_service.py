"""Alert rule evaluation, HMAC-SHA256 signing, and webhook delivery auditing."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from orbitalguard_api.config import get_settings
from orbitalguard_api.db.models import AlertDelivery, AlertRule, AnalysisRun, ConjunctionEvent
from orbitalguard_api.metrics import ALERTS_DISPATCHED_TOTAL
from orbitalguard_core.constants import ADVISORY_NOTICE


def compute_hmac_signature(secret: str, payload_bytes: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()


def send_webhook_with_retry(
    webhook_url: str,
    payload: dict[str, Any],
    max_retries: int = 2,
    backoff_base_seconds: float = 0.5,
) -> tuple[str, int | None]:
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    sig = compute_hmac_signature(get_settings().alert_hmac_secret, body)
    headers = {
        "Content-Type": "application/json",
        "X-OrbitalGuard-Signature": f"sha256={sig}",
    }

    last_status: int | None = None
    for attempt in range(max_retries + 1):
        try:
            with httpx.Client(timeout=5.0) as client:
                resp = client.post(webhook_url, content=body, headers=headers)
                last_status = resp.status_code
                if 200 <= resp.status_code < 300:
                    return "DELIVERED", resp.status_code
        except Exception:
            last_status = None
        if attempt < max_retries:
            time.sleep(backoff_base_seconds * (2**attempt))
    return "FAILED", last_status


def evaluate_alerts_for_run(db: Session, run_id: uuid.UUID) -> list[AlertDelivery]:
    """Evaluate active alert rules against a completed run and persist/dispatch deliveries."""
    run = db.get(AnalysisRun, run_id)
    if run is None or run.status != "COMPLETED":
        return []

    rules = db.scalars(select(AlertRule).where(AlertRule.is_active.is_(True))).all()
    if not rules:
        return []

    events = db.scalars(
        select(ConjunctionEvent)
        .options(
            joinedload(ConjunctionEvent.object_a),
            joinedload(ConjunctionEvent.object_b),
            joinedload(ConjunctionEvent.assessment),
        )
        .where(ConjunctionEvent.run_id == run_id)
    ).all()

    deliveries: list[AlertDelivery] = []
    for rule in rules:
        watched_ids: set[int] | None = None
        if rule.watchlist_id is not None and rule.watchlist is not None:
            watched_ids = {int(n) for n in rule.watchlist.norad_ids}

        for ev in events:
            assessment = ev.assessment
            if assessment is None:
                continue

            if watched_ids is not None and (
                ev.object_a.norad_id not in watched_ids
                and ev.object_b.norad_id not in watched_ids
            ):
                continue

            stale_hit = bool(assessment.quality_flags.get("stale_data_flag"))
            triggered = (
                assessment.priority_score >= rule.min_priority_score
                or ev.miss_distance_km <= rule.max_miss_distance_km
                or (rule.trigger_on_stale and stale_hit)
            )
            if not triggered:
                continue

            payload = {
                "rule_id": str(rule.id),
                "rule_name": rule.name,
                "run_id": str(run_id),
                "event_id": str(ev.id),
                "pair": f"{ev.object_a.name} ({ev.object_a.norad_id}) vs "
                f"{ev.object_b.name} ({ev.object_b.norad_id})",
                "tca_utc": ev.tca_utc.isoformat(),
                "miss_distance_km": round(ev.miss_distance_km, 4),
                "priority_score": round(assessment.priority_score, 2),
                "uncertainty_mode": assessment.uncertainty_mode,
                "stale_data_flag": stale_hit,
                "advisory_notice": ADVISORY_NOTICE,
            }
            if rule.webhook_url:
                status, http_status = send_webhook_with_retry(rule.webhook_url, payload)
            else:
                status, http_status = "RECORDED", None

            delivery = AlertDelivery(
                rule_id=rule.id,
                event_id=ev.id,
                status=status,
                http_status=http_status,
                payload_json=payload,
            )
            db.add(delivery)
            deliveries.append(delivery)
            ALERTS_DISPATCHED_TOTAL.labels(status=status).inc()

    if deliveries:
        db.commit()
    return deliveries
