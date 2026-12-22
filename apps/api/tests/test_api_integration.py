"""End-to-end FastAPI + SQLAlchemy + Alembic + Celery integration tests."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from orbitalguard_api.config import get_settings
from orbitalguard_api.db.session import _ENGINE_CACHE, _SESSION_CACHE
from orbitalguard_api.main import create_app
from orbitalguard_api.services.alert_service import compute_hmac_signature
from orbitalguard_api.workers.celery_app import celery_app
from orbitalguard_core.constants import ADVISORY_NOTICE
from orbitalguard_core.ingestion import parse_omm_json


@pytest.fixture()
def api_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "test_orbitalguard.db"
    db_url = f"sqlite+pysqlite:///{db_file.as_posix()}"

    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("CELERY_TASK_ALWAYS_EAGER", "true")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:6399/0")
    monkeypatch.setenv("ALERT_HMAC_SECRET", "test-secret-key")
    get_settings.cache_clear()
    _ENGINE_CACHE.clear()
    _SESSION_CACHE.clear()
    celery_app.conf.task_always_eager = True

    # Verify Alembic migration builds all tables cleanly
    alembic_ini = Path(__file__).resolve().parents[1] / "alembic.ini"
    alembic_cfg = Config(str(alembic_ini))
    alembic_cfg.set_main_option(
        "script_location", str(Path(__file__).resolve().parents[1] / "alembic")
    )
    command.upgrade(alembic_cfg, "head")

    app = create_app()
    with TestClient(app) as client:
        yield client

    get_settings.cache_clear()
    for eng in _ENGINE_CACHE.values():
        eng.dispose()
    _ENGINE_CACHE.clear()
    _SESSION_CACHE.clear()


def _sample_catalog_payload(epoch: datetime) -> list[dict[str, object]]:
    return [
        {
            "OBJECT_NAME": "OG-PRIMARY-100001",
            "OBJECT_ID": "2026-001A",
            "EPOCH": (epoch - timedelta(hours=80)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "MEAN_MOTION": 15.0,
            "ECCENTRICITY": 0.0001,
            "INCLINATION": 53.0,
            "RA_OF_ASC_NODE": 135.089145,
            "ARG_OF_PERICENTER": 0.0,
            "MEAN_ANOMALY": 257.978538,
            "NORAD_CAT_ID": 100001,
            "BSTAR": 0.0002,
            "OBJECT_TYPE": "PAYLOAD",
        },
        {
            "OBJECT_NAME": "OG-DEBRIS-100002",
            "OBJECT_ID": "1999-025DX",
            "EPOCH": epoch.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "MEAN_MOTION": 15.0,
            "ECCENTRICITY": 0.0001,
            "INCLINATION": 97.5,
            "RA_OF_ASC_NODE": 120.0,
            "ARG_OF_PERICENTER": 0.0,
            "MEAN_ANOMALY": 268.125,
            "NORAD_CAT_ID": 100002,
            "BSTAR": 0.00005,
            "OBJECT_TYPE": "DEBRIS",
        },
        {
            "OBJECT_NAME": "OG-PAYLOAD-100003",
            "OBJECT_ID": "2026-002A",
            "EPOCH": epoch.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "MEAN_MOTION": 15.0,
            "ECCENTRICITY": 0.0001,
            "INCLINATION": 53.0,
            "RA_OF_ASC_NODE": 120.250216,
            "ARG_OF_PERICENTER": 0.0,
            "MEAN_ANOMALY": 267.949204,
            "NORAD_CAT_ID": 100003,
            "OBJECT_TYPE": "PAYLOAD",
        },
        {
            "OBJECT_NAME": "INVALID-ECC",
            "EPOCH": epoch.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "MEAN_MOTION": 15.0,
            "ECCENTRICITY": 1.25,
            "INCLINATION": 53.0,
            "RA_OF_ASC_NODE": 10.0,
            "ARG_OF_PERICENTER": 0.0,
            "MEAN_ANOMALY": 0.0,
            "NORAD_CAT_ID": 100004,
        },
    ]


def test_end_to_end_ingest_screen_replay_export_and_alerts(
    api_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    epoch = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)

    # 1. Health & Metrics
    health = api_client.get("/healthz")
    assert health.status_code == 200
    assert health.json()["database"] == "ok"
    assert health.json()["advisory_notice"] == ADVISORY_NOTICE

    metrics = api_client.get("/metrics")
    assert metrics.status_code == 200
    assert "orbitalguard_" in metrics.text

    # 2. Upload OMM JSON with 6-digit NORAD IDs + 1 invalid record
    catalog_bytes = json.dumps(_sample_catalog_payload(epoch)).encode("utf-8")
    up = api_client.post(
        "/api/v1/catalog/ingest/upload",
        files={"file": ("demo.json", catalog_bytes, "application/json")},
        data={"source_name": "synthetic_omm_demo"},
    )
    assert up.status_code == 201
    src = up.json()
    assert src["accepted_count"] == 3
    assert src["rejected_count"] == 1
    assert src["advisory_notice"] == ADVISORY_NOTICE
    source_id = src["id"]

    # Verify sources & objects explorer
    sources = api_client.get("/api/v1/catalog/sources")
    assert sources.status_code == 200
    assert sources.json()["total"] == 1

    objs = api_client.get("/api/v1/catalog/objects?search=100001")
    assert objs.status_code == 200
    assert objs.json()["total"] == 1
    assert objs.json()["items"][0]["norad_id"] == 100001

    # 3. Create Watchlist & Alert Rule
    wl_resp = api_client.post(
        "/api/v1/watchlists",
        json={
            "name": "Primary Constellation",
            "description": "Watched 6-digit payload",
            "norad_ids": [100001],
        },
    )
    assert wl_resp.status_code == 201
    watchlist_id = wl_resp.json()["id"]

    rule_resp = api_client.post(
        "/api/v1/alert-rules",
        json={
            "name": "High Priority or Close Miss",
            "watchlist_id": watchlist_id,
            "min_priority_score": 40.0,
            "max_miss_distance_km": 10.0,
            "trigger_on_stale": True,
        },
    )
    assert rule_resp.status_code == 201

    # 4. Launch async screening run
    run_create = api_client.post(
        "/api/v1/runs",
        json={
            "source_id": source_id,
            "watchlist_id": watchlist_id,
            "start_time_utc": epoch.isoformat(),
            "horizon_hours": 1.0,
            "step_seconds": 60,
            "threshold_km": 15.0,
        },
    )
    assert run_create.status_code == 202
    run_id = run_create.json()["run_id"]

    run_detail = api_client.get(f"/api/v1/runs/{run_id}")
    assert run_detail.status_code == 200
    rj = run_detail.json()
    assert rj["status"] == "COMPLETED"
    assert rj["event_count"] >= 2
    assert rj["uncertainty_mode_coverage"] == 1.0
    assert rj["explanation_coverage"] == 1.0
    assert rj["proxy_only_count"] == rj["event_count"]

    # SSE stream emits terminal COMPLETED frame immediately
    sse = api_client.get(f"/api/v1/runs/{run_id}/stream")
    assert sse.status_code == 200
    assert "COMPLETED" in sse.text

    # 5. Events, Detail, Geometry, Benchmarks, Exports
    ev_list = api_client.get(f"/api/v1/runs/{run_id}/events")
    assert ev_list.status_code == 200
    events = ev_list.json()["items"]
    assert len(events) >= 2
    first_ev = events[0]
    assert first_ev["uncertainty_mode"] == "PROXY_ONLY"
    assert first_ev["formal_pc"] is None
    assert "distance_only" in first_ev["baseline_ranks"]

    ev_detail = api_client.get(f"/api/v1/events/{first_ev['id']}")
    assert ev_detail.status_code == 200
    detail_json = ev_detail.json()
    contrib_sum = sum(f["contribution_points"] for f in detail_json["factor_breakdown"])
    assert abs(contrib_sum - detail_json["event"]["priority_score"]) < 1e-6

    geom = api_client.get(f"/api/v1/events/{first_ev['id']}/geometry")
    assert geom.status_code == 200
    gj = geom.json()
    assert len(gj["separation_series"]) > 10
    assert len(gj["orbit_path_a_km"]) > 50

    bench = api_client.get(f"/api/v1/runs/{run_id}/benchmarks")
    assert bench.status_code == 200
    assert len(bench.json()["benchmarks"]) == 3

    csv_exp = api_client.get(f"/api/v1/runs/{run_id}/export?format=csv")
    assert csv_exp.status_code == 200
    assert ADVISORY_NOTICE in csv_exp.text
    assert "PROXY_ONLY" in csv_exp.text

    json_exp = api_client.get(f"/api/v1/runs/{run_id}/export?format=json")
    assert json_exp.status_code == 200
    assert json_exp.json()["advisory_notice"] == ADVISORY_NOTICE

    # 6. Deterministic replay check
    replay = api_client.post(f"/api/v1/runs/{run_id}/replay")
    assert replay.status_code == 202
    replay_id = replay.json()["run_id"]
    replay_events = api_client.get(f"/api/v1/runs/{replay_id}/events").json()["items"]
    assert [
        (e["event_key"], round(e["miss_distance_km"], 8), round(e["priority_score"], 8))
        for e in events
    ] == [
        (e["event_key"], round(e["miss_distance_km"], 8), round(e["priority_score"], 8))
        for e in replay_events
    ]

    # 7. Alerts feed verified
    alerts = api_client.get("/api/v1/alerts")
    assert alerts.status_code == 200
    assert alerts.json()["total"] >= 1
    assert alerts.json()["items"][0]["status"] == "RECORDED"

    # 8. CelesTrak async ingest mocked cleanly
    from orbitalguard_core.ingestion import CelestrakOMMAdapter

    mock_omm = json.dumps(_sample_catalog_payload(epoch)[:2])
    monkeypatch.setattr(
        CelestrakOMMAdapter,
        "fetch",
        lambda _self: parse_omm_json(mock_omm, source_name="celestrak:active"),
    )
    ct = api_client.post("/api/v1/catalog/ingest/celestrak", json={"group": "active", "limit": 2})
    assert ct.status_code == 202
    assert uuid.UUID(ct.json()["source_id"])

    # Verify HMAC helper determinism
    assert compute_hmac_signature("secret", b"{}") == compute_hmac_signature("secret", b"{}")

    # 9. Security headers & Gemini AI Copilot endpoints (mocked)
    assert health.headers.get("X-Content-Type-Options") == "nosniff"
    assert health.headers.get("X-Frame-Options") == "DENY"

    from orbitalguard_api.services import copilot_service

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    get_settings.cache_clear()
    monkeypatch.setattr(
        copilot_service,
        "_call_gemini",
        lambda _p: (
            "Grounded triage brief (PROXY_ONLY, formal Pc withheld).",
            "gemini-2.5-flash",
        ),
    )
    brief_resp = api_client.post(f"/api/v1/runs/{run_id}/brief")
    assert brief_resp.status_code == 200
    assert "PROXY_ONLY" in brief_resp.json()["brief"]

    ask_resp = api_client.post(
        f"/api/v1/events/{first_ev['id']}/ask",
        json={"question": "Why is this ranked #1?"},
    )
    assert ask_resp.status_code == 200
    assert ask_resp.json()["model"] == "gemini-2.5-flash"

    # 10. Upload size cap (413) & AUTH_REQUIRED enforcement (401)
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "16")
    get_settings.cache_clear()
    too_big = api_client.post(
        "/api/v1/catalog/ingest/upload",
        files={"file": ("big.json", b"x" * 64, "application/json")},
    )
    assert too_big.status_code == 413

    monkeypatch.setenv("AUTH_REQUIRED", "true")
    get_settings.cache_clear()
    unauth = api_client.get("/api/v1/runs")
    assert unauth.status_code == 401

    # Cross-tenant isolation check (User A creates watchlist; User B gets 404)
    from orbitalguard_api import auth as auth_mod

    user_a = auth_mod.AuthenticatedUser(user_id=uuid.uuid4(), email="a@example.com")
    user_b = auth_mod.AuthenticatedUser(user_id=uuid.uuid4(), email="b@example.com")
    monkeypatch.setattr(
        auth_mod,
        "_verify_supabase_token",
        lambda tok: user_a if tok == "tok-a" else user_b,
    )
    wl_a = api_client.post(
        "/api/v1/watchlists",
        json={"name": "Tenant-A-Fleet", "norad_ids": [25544]},
        headers={"Authorization": "Bearer tok-a"},
    )
    assert wl_a.status_code == 201
    wl_a_id = wl_a.json()["id"]
    assert (
        api_client.get(
            f"/api/v1/watchlists/{wl_a_id}",
            headers={"Authorization": "Bearer tok-b"},
        ).status_code
        == 404
    )
    assert (
        api_client.delete(
            f"/api/v1/watchlists/{wl_a_id}",
            headers={"Authorization": "Bearer tok-b"},
        ).status_code
        == 404
    )
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    get_settings.cache_clear()
