# OrbitalGuard — Commercial SSA & Conjunction Triage Platform

**Advisory Notice:** *Advisory screening output only; not certified for operational collision avoidance.*

OrbitalGuard is a containerized Space Situational Awareness (SSA) and conjunction triage platform featuring:
- **Framework-Free Astrodynamics Core (`packages/orbitalguard_core`):** Native 6-digit NORAD OMM (JSON/CSV/XML), 2/3-line TLE & CDM covariance ingestion with quarantine rejection reporting; vectorized `sgp4.SatrecArray` propagation (TEME/UTC); 2-phase `cKDTree` + segment-distance broad-phase screening with bounded Brent sub-second TCA refinement.
- **Strict Uncertainty Separation:** Enforces `COVARIANCE_AVAILABLE` (Cholesky-validated Foster 2D $P_c$) vs `PROXY_ONLY` (`formal_pc = None`, explicit element age, horizon, and LEO drag-sensitivity indicators).
- **Explainable Observation Prioritisation & Controlled Benchmarks:** Multi-factor weighted scoring (`0–100`) with exact factor reconciliation alongside `distance_only` and `rule_based` baselines (Spearman $\rho$, Top-$k$ overlap, and stale/high-uncertainty promotion metrics).
- **FastAPI + PostgreSQL 16 + Celery/Redis (`apps/api`):** Async REST API, Server-Sent Events (SSE) progress streaming, deterministic `/replay`, streaming CSV/JSON exports, HMAC-SHA256 webhook alerts, `/healthz`, and Prometheus `/metrics`.
- **Mission-Control Frontend (`apps/web`):** Next.js 15 TypeScript UI with React Three Fiber 3D ECI globe, Recharts separation & factor-attribution charts, and Benchmark Studio.

## Quick Start (Docker Compose)

```bash
docker compose up --build -d
docker compose exec api python /app/scripts/seed_demo_snapshot.py --api-url http://localhost:8000
```

- Web UI: http://localhost:3000
- API Docs: http://localhost:8000/docs

## Local Development & Verification

```bash
# Python core + API checks
.venv/Scripts/python.exe -m ruff check packages apps scripts
.venv/Scripts/python.exe -m mypy --strict packages/orbitalguard_core/src apps/api/src
.venv/Scripts/python.exe -m pytest packages/orbitalguard_core/tests apps/api/tests

# Frontend checks
cd apps/web
npm run typecheck && npm run lint && npm run build
```
