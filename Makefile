.PHONY: lint typecheck test test-core test-api web-check migrate dev seed up down

PYTHON ?= .venv/Scripts/python.exe

lint:
	$(PYTHON) -m ruff check packages apps scripts

typecheck:
	$(PYTHON) -m mypy packages/orbitalguard_core/src apps/api/src
	cd apps/web && npm.cmd run typecheck

test-core:
	$(PYTHON) -m pytest packages/orbitalguard_core/tests

test-api:
	$(PYTHON) -m pytest apps/api/tests

test: test-core test-api

web-check:
	cd apps/web && npm.cmd run typecheck && npm.cmd run build

migrate:
	cd apps/api && ../../$(PYTHON) -m alembic upgrade head

seed:
	$(PYTHON) scripts/seed_demo_snapshot.py

up:
	docker compose up --build -d

down:
	docker compose down
