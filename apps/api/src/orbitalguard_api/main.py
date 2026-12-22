"""FastAPI application entrypoint for OrbitalGuard."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from orbitalguard_api.config import get_settings
from orbitalguard_api.db.base import Base
from orbitalguard_api.db.session import get_engine
from orbitalguard_api.logging_utils import configure_logging
from orbitalguard_api.routers import alerts, catalog, copilot, events, ops, runs, watchlists
from orbitalguard_core.constants import ADVISORY_NOTICE, SOFTWARE_VERSION


def _ensure_sqlite_columns(database_url: str) -> None:
    """Create tables and add owner_id columns on local SQLite DB if upgrading in-place."""
    engine = get_engine(database_url)
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        for table in ("data_sources", "watchlists", "analysis_runs", "alert_rules"):
            cols = {
                row[1]
                for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
            }
            if "owner_id" not in cols:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN owner_id CHAR(32)"))


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    if settings.database_url.startswith("sqlite"):
        _ensure_sqlite_columns(settings.database_url)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="OrbitalGuard SSA API",
        version=SOFTWARE_VERSION,
        description=f"Commercial SSA & Conjunction Triage API. {ADVISORY_NOTICE}",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    logger = structlog.get_logger("orbitalguard.http")
    rate_buckets: dict[str, deque[float]] = defaultdict(deque)

    @app.middleware("http")
    async def security_rate_limit_and_logging(
        request: Request,
        call_next: object,
    ) -> Response:
        # Sliding-window per-IP rate limiting (exempt /healthz and /metrics)
        path = request.url.path
        if path not in ("/healthz", "/metrics") and settings.rate_limit_per_minute > 0:
            client_ip = request.client.host if request.client else "unknown"
            now = time.monotonic()
            bucket = rate_buckets[client_ip]
            cutoff = now - 60.0
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= settings.rate_limit_per_minute:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Rate limit exceeded; retry shortly."},
                    headers={"Retry-After": "60"},
                )
            bucket.append(now)

        start = time.perf_counter()
        response: Response = await call_next(request)  # type: ignore[operator]
        elapsed_ms = (time.perf_counter() - start) * 1000.0

        # Production security headers
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )

        logger.info(
            "http_request",
            method=request.method,
            path=path,
            status_code=response.status_code,
            duration_ms=round(elapsed_ms, 2),
        )
        return response

    app.include_router(ops.router)
    app.include_router(catalog.router)
    app.include_router(runs.router)
    app.include_router(events.router)
    app.include_router(watchlists.router)
    app.include_router(alerts.router)
    app.include_router(copilot.router)
    return app


app = create_app()
