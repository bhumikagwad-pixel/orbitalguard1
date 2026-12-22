"""Operational health checks and Prometheus metrics endpoints."""

from __future__ import annotations

from typing import Annotated

import redis
from fastapi import APIRouter, Depends, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from sqlalchemy.orm import Session

from orbitalguard_api.config import get_settings
from orbitalguard_api.db.session import get_db
from orbitalguard_core.constants import ADVISORY_NOTICE, SOFTWARE_VERSION

router = APIRouter(tags=["ops"])


@router.get("/healthz")
def healthz(db: Annotated[Session, Depends(get_db)]) -> dict[str, str]:
    db_status = "ok"
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        db_status = f"error: {exc}"

    redis_status = "ok"
    try:
        client = redis.Redis.from_url(get_settings().redis_url, socket_connect_timeout=0.5)
        client.ping()
        client.close()
    except Exception:
        redis_status = "unavailable"

    overall = "ok" if db_status == "ok" else "degraded"
    return {
        "status": overall,
        "database": db_status,
        "redis": redis_status,
        "software_version": SOFTWARE_VERSION,
        "advisory_notice": ADVISORY_NOTICE,
    }


@router.get("/metrics")
def metrics() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
