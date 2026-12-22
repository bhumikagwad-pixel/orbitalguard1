"""Populate OrbitalGuard with a reproducible demo catalog, watchlist, alert rule, and run."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages" / "orbitalguard_core" / "src"))
sys.path.insert(0, str(ROOT / "apps" / "api" / "src"))

from orbitalguard_core.ingestion import parse_cdm_covariances, parse_omm_json  # noqa: E402
from orbitalguard_core.schemas import PrioritisationWeights  # noqa: E402


def build_demo_dataset(base_epoch: datetime | None = None) -> tuple[str, str]:
    """Create reproducible OMM JSON (nominal, stale-TLE, 6-digit NORAD, high-drag) + CDM JSON."""
    epoch = (base_epoch or datetime(2026, 12, 7, 12, 0, tzinfo=UTC)).replace(
        minute=0, second=0, microsecond=0
    )

    omm_records: list[dict[str, Any]] = [
        # Pair 1: Watched stale-TLE primary (88h old) vs polar debris crosser
        {
            "OBJECT_NAME": "ORBITALGUARD-SAT-1",
            "OBJECT_ID": "2026-011A",
            "EPOCH": (epoch - timedelta(hours=88)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "MEAN_MOTION": 15.0,
            "ECCENTRICITY": 0.0001,
            "INCLINATION": 53.0,
            "RA_OF_ASC_NODE": 136.5,
            "ARG_OF_PERICENTER": 0.0,
            "MEAN_ANOMALY": 256.8,
            "NORAD_CAT_ID": 100001,
            "BSTAR": 0.00022,
            "OBJECT_TYPE": "PAYLOAD",
            "COUNTRY_CODE": "US",
        },
        {
            "OBJECT_NAME": "COSMOS 2251 DEB-A",
            "OBJECT_ID": "1993-036SX",
            "EPOCH": epoch.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "MEAN_MOTION": 15.0,
            "ECCENTRICITY": 0.0001,
            "INCLINATION": 97.5,
            "RA_OF_ASC_NODE": 120.0,
            "ARG_OF_PERICENTER": 0.0,
            "MEAN_ANOMALY": 268.125,
            "NORAD_CAT_ID": 100002,
            "BSTAR": 0.00008,
            "OBJECT_TYPE": "DEBRIS",
            "COUNTRY_CODE": "CIS",
        },
        # Pair 2: Fresh nominal crossing payload (same orbital shell, tight miss distance)
        {
            "OBJECT_NAME": "STARLINK-100003",
            "OBJECT_ID": "2026-044B",
            "EPOCH": epoch.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "MEAN_MOTION": 15.0,
            "ECCENTRICITY": 0.0001,
            "INCLINATION": 53.0,
            "RA_OF_ASC_NODE": 120.250216,
            "ARG_OF_PERICENTER": 0.0,
            "MEAN_ANOMALY": 267.949204,
            "NORAD_CAT_ID": 100003,
            "BSTAR": 0.00004,
            "OBJECT_TYPE": "PAYLOAD",
            "COUNTRY_CODE": "US",
        },
        # Pair 3: Validated CDM covariance pair (COVARIANCE_AVAILABLE demo)
        {
            "OBJECT_NAME": "SENTINEL-6-DEMO",
            "OBJECT_ID": "2025-088A",
            "EPOCH": epoch.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "MEAN_MOTION": 14.3,
            "ECCENTRICITY": 0.0002,
            "INCLINATION": 98.6,
            "RA_OF_ASC_NODE": 45.0,
            "ARG_OF_PERICENTER": 0.0,
            "MEAN_ANOMALY": 260.0,
            "NORAD_CAT_ID": 25544,
            "BSTAR": 0.00003,
            "OBJECT_TYPE": "PAYLOAD",
            "COUNTRY_CODE": "ESA",
        },
        {
            "OBJECT_NAME": "FENGYUN 1C DEB-200105",
            "OBJECT_ID": "1999-025DX",
            "EPOCH": (epoch - timedelta(hours=12)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "MEAN_MOTION": 14.3,
            "ECCENTRICITY": 0.0002,
            "INCLINATION": 66.0,
            "RA_OF_ASC_NODE": 42.222979,
            "ARG_OF_PERICENTER": 0.0,
            "MEAN_ANOMALY": 206.81649,
            "NORAD_CAT_ID": 200105,
            "BSTAR": 0.00015,
            "OBJECT_TYPE": "DEBRIS",
            "COUNTRY_CODE": "PRC",
        },
        # Additional background constellation & debris objects
        {
            "OBJECT_NAME": "ONEWEB-300010",
            "OBJECT_ID": "2026-070A",
            "EPOCH": (epoch - timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "MEAN_MOTION": 13.15,
            "ECCENTRICITY": 0.0004,
            "INCLINATION": 87.9,
            "RA_OF_ASC_NODE": 210.0,
            "ARG_OF_PERICENTER": 45.0,
            "MEAN_ANOMALY": 120.0,
            "NORAD_CAT_ID": 300010,
            "BSTAR": 0.00001,
            "OBJECT_TYPE": "PAYLOAD",
        },
        {
            "OBJECT_NAME": "SL-16 R/B-400012",
            "OBJECT_ID": "1998-045B",
            "EPOCH": (epoch - timedelta(hours=110)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "MEAN_MOTION": 14.2,
            "ECCENTRICITY": 0.002,
            "INCLINATION": 71.0,
            "RA_OF_ASC_NODE": 300.0,
            "ARG_OF_PERICENTER": 15.0,
            "MEAN_ANOMALY": 80.0,
            "NORAD_CAT_ID": 400012,
            "BSTAR": 0.00035,
            "OBJECT_TYPE": "ROCKET_BODY",
        },
    ]

    # Provide validated RTN covariance ONLY for (25544, 200105) so UI shows both modes
    cdm_covariances = [
        {
            "norad_id": 25544,
            "epoch_utc": epoch.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "reference_frame": "RTN",
            "CR_R": 0.02,
            "CT_R": 0.002,
            "CT_T": 0.15,
            "CN_R": 0.0,
            "CN_T": 0.0,
            "CN_N": 0.015,
            "hard_body_radius_m": 12.0,
            "cdm_id": "DEMO-CDM-25544",
        },
        {
            "norad_id": 200105,
            "epoch_utc": epoch.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "reference_frame": "RTN",
            "CR_R": 0.05,
            "CT_R": 0.004,
            "CT_T": 0.30,
            "CN_R": 0.0,
            "CN_T": 0.0,
            "CN_N": 0.03,
            "hard_body_radius_m": 8.0,
            "cdm_id": "DEMO-CDM-200105",
        },
    ]
    return json.dumps(omm_records, indent=2), json.dumps(cdm_covariances, indent=2)


def seed_via_api(api_url: str) -> str:
    omm_json, cdm_json = build_demo_dataset()
    with httpx.Client(base_url=api_url, timeout=30.0) as client:
        up = client.post(
            "/api/v1/catalog/ingest/upload",
            files={
                "file": ("demo_catalog.json", omm_json.encode("utf-8"), "application/json"),
                "covariance_file": ("demo_cdm.json", cdm_json.encode("utf-8"), "application/json"),
            },
            data={"source_name": "orbitalguard_demo_snapshot"},
        )
        up.raise_for_status()
        source_id = up.json()["id"]

        # Create or reuse watchlist
        wls = client.get("/api/v1/watchlists").json()["items"]
        existing_wl = next((w for w in wls if w["name"] == "OrbitalGuard Demo Fleet"), None)
        if existing_wl:
            watchlist_id = existing_wl["id"]
        else:
            wl = client.post(
                "/api/v1/watchlists",
                json={
                    "name": "OrbitalGuard Demo Fleet",
                    "description": "Watched commercial payloads (6-digit + ISS demo)",
                    "norad_ids": [100001, 25544],
                },
            )
            wl.raise_for_status()
            watchlist_id = wl.json()["id"]

        rules = client.get("/api/v1/alert-rules").json()["items"]
        if not any(r["name"] == "Critical Conjunction Triage" for r in rules):
            client.post(
                "/api/v1/alert-rules",
                json={
                    "name": "Critical Conjunction Triage",
                    "watchlist_id": watchlist_id,
                    "min_priority_score": 50.0,
                    "max_miss_distance_km": 10.0,
                    "trigger_on_stale": True,
                },
            ).raise_for_status()

        run_resp = client.post(
            "/api/v1/runs",
            json={
                "source_id": source_id,
                "watchlist_id": watchlist_id,
                "start_time_utc": "2026-12-07T12:00:00Z",
                "horizon_hours": 2.0,
                "step_seconds": 60,
                "threshold_km": 25.0,
            },
        )
        run_resp.raise_for_status()
        run_id = str(run_resp.json()["run_id"])

        for _ in range(60):
            r = client.get(f"/api/v1/runs/{run_id}").json()
            if r["status"] in ("COMPLETED", "FAILED"):
                print(
                    f"Seeded via API: run_id={run_id} status={r['status']} "
                    f"events={r['event_count']}"
                )
                return run_id
            time.sleep(0.5)
        raise TimeoutError(f"Seeded run {run_id} did not finish within 30s")


def seed_direct_db() -> str:
    from sqlalchemy import select

    from orbitalguard_api.config import get_settings
    from orbitalguard_api.db.base import Base
    from orbitalguard_api.db.models import AlertRule, Watchlist
    from orbitalguard_api.db.session import get_engine, get_session_factory
    from orbitalguard_api.schemas import CreateRunRequest
    from orbitalguard_api.services.catalog_service import persist_ingestion_result
    from orbitalguard_api.services.run_service import create_queued_run, execute_screening_run

    settings = get_settings()
    if settings.database_url.startswith("sqlite"):
        Base.metadata.create_all(bind=get_engine(settings.database_url))

    omm_json, cdm_json = build_demo_dataset()
    ingestion = parse_omm_json(omm_json, source_name="orbitalguard_demo_snapshot")
    covs, _ = parse_cdm_covariances(cdm_json)

    factory = get_session_factory(settings.database_url)
    with factory() as db:
        source = persist_ingestion_result(
            db=db,
            result=ingestion,
            source_type="demo_seed",
            covariances=covs,
        )
        wl = db.scalar(select(Watchlist).where(Watchlist.name == "OrbitalGuard Demo Fleet"))
        if wl is None:
            wl = Watchlist(
                name="OrbitalGuard Demo Fleet",
                description="Watched commercial payloads (6-digit + ISS demo)",
                norad_ids=[100001, 25544],
                weight_profile=PrioritisationWeights().normalized().model_dump(mode="json"),
            )
            db.add(wl)
            db.commit()
            db.refresh(wl)

        rule = db.scalar(
            select(AlertRule).where(AlertRule.name == "Critical Conjunction Triage")
        )
        if rule is None:
            db.add(
                AlertRule(
                    name="Critical Conjunction Triage",
                    watchlist_id=wl.id,
                    min_priority_score=50.0,
                    max_miss_distance_km=10.0,
                    trigger_on_stale=True,
                )
            )
            db.commit()

        run = create_queued_run(
            db,
            CreateRunRequest(
                source_id=source.id,
                watchlist_id=wl.id,
                start_time_utc=datetime(2026, 12, 7, 12, 0, tzinfo=UTC),
                horizon_hours=2.0,
                step_seconds=60,
                threshold_km=25.0,
            ),
        )
        completed = execute_screening_run(db, run.id)
        print(f"Seeded direct DB: run_id={completed.id} status={completed.status}")
        return str(completed.id)


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed OrbitalGuard demo snapshot and run.")
    parser.add_argument("--api-url", default="http://localhost:8000")
    parser.add_argument("--direct-db", action="store_true")
    args = parser.parse_args()

    if args.direct_db:
        seed_direct_db()
        return

    try:
        with httpx.Client(timeout=2.0) as client:
            if client.get(f"{args.api_url}/healthz").status_code == 200:
                seed_via_api(args.api_url)
                return
    except Exception:
        pass

    seed_direct_db()


if __name__ == "__main__":
    main()
