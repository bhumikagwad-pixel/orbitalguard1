"""Celery background tasks for CelesTrak ingestion and screening runs."""

from __future__ import annotations

import uuid

from orbitalguard_api.db.models import DataSource
from orbitalguard_api.db.session import get_session_factory
from orbitalguard_api.metrics import INGESTIONS_TOTAL
from orbitalguard_api.services.catalog_service import persist_ingestion_result
from orbitalguard_api.services.run_service import execute_screening_run
from orbitalguard_api.workers.celery_app import celery_app
from orbitalguard_core.ingestion import CelestrakOMMAdapter
from orbitalguard_core.schemas import SourceFormat


@celery_app.task(name="orbitalguard.ingest_celestrak")
def ingest_celestrak_task(
    source_id_str: str,
    group: str = "active",
    limit: int | None = 250,
) -> dict[str, str]:
    source_id = uuid.UUID(source_id_str)
    factory = get_session_factory()
    with factory() as db:
        try:
            adapter = CelestrakOMMAdapter(
                group=group,
                output_format=SourceFormat.OMM_JSON,
                limit=limit,
            )
            result = adapter.fetch()
            persist_ingestion_result(
                db=db,
                result=result,
                source_type="celestrak_omm",
                existing_source_id=source_id,
            )
            return {"source_id": str(source_id), "status": "READY"}
        except Exception as exc:
            src = db.get(DataSource, source_id)
            if src is not None:
                src.status = "FAILED"
                src.rejection_report = [{"line_number": 1, "reason": str(exc)}]
                db.commit()
            INGESTIONS_TOTAL.labels(source_type="celestrak_omm", status="failed").inc()
            raise


@celery_app.task(name="orbitalguard.execute_run")
def execute_run_task(run_id_str: str) -> dict[str, str]:
    run_id = uuid.UUID(run_id_str)
    factory = get_session_factory()
    with factory() as db:
        run = execute_screening_run(db=db, run_id=run_id)
        return {"run_id": str(run.id), "status": run.status}
