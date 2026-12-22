"""Redis Pub/Sub + DB fallback SSE progress streaming for analysis runs."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncGenerator

import redis
from sqlalchemy.orm import Session, sessionmaker

from orbitalguard_api.config import get_settings
from orbitalguard_api.db.models import AnalysisRun

TERMINAL_STATUSES = {"COMPLETED", "FAILED"}


def publish_run_stage(
    run_id: uuid.UUID | str,
    stage: str,
    status: str,
    detail: str | None = None,
) -> None:
    """Publish a stage transition to Redis Pub/Sub (no-op if Redis unavailable)."""
    payload = json.dumps(
        {"run_id": str(run_id), "stage": stage, "status": status, "detail": detail}
    )
    try:
        client = redis.Redis.from_url(get_settings().redis_url, socket_connect_timeout=0.5)
        client.publish(f"orbitalguard:run:{run_id}", payload)
        client.close()
    except Exception:
        pass


async def stream_run_progress(
    run_id: uuid.UUID,
    session_factory: sessionmaker[Session],
) -> AsyncGenerator[str, None]:
    """Yield SSE frames reflecting pipeline stage transitions until completion."""
    last_key: tuple[str, str] | None = None

    for _ in range(600):
        with session_factory() as db:
            run = db.get(AnalysisRun, run_id)
            if run is None:
                missing_frame = json.dumps(
                    {"run_id": str(run_id), "status": "NOT_FOUND", "stage": "NOT_FOUND"}
                )
                yield f"data: {missing_frame}\n\n"
                return
            current_key = (run.stage, run.status)
            if current_key != last_key:
                last_key = current_key
                frame = {
                    "run_id": str(run_id),
                    "stage": run.stage,
                    "status": run.status,
                    "runtime_ms": run.runtime_ms,
                    "error_message": run.error_message,
                }
                yield f"data: {json.dumps(frame)}\n\n"
            if run.status in TERMINAL_STATUSES:
                return
        await asyncio.sleep(0.25)
