"""Celery application instance configured from settings."""

from __future__ import annotations

from celery import Celery

from orbitalguard_api.config import get_settings

settings = get_settings()

celery_app = Celery(
    "orbitalguard",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["orbitalguard_api.workers.tasks"],
)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_always_eager=settings.celery_task_always_eager,
    task_eager_propagates=True,
    broker_connection_retry_on_startup=True,
)
