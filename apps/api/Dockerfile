FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential curl \
    && rm -rf /var/lib/apt/lists/*

COPY packages/orbitalguard_core /app/packages/orbitalguard_core
COPY apps/api /app/apps/api
COPY scripts /app/scripts

RUN pip install --upgrade pip \
    && pip install -e /app/packages/orbitalguard_core \
    && pip install -e /app/apps/api

WORKDIR /app/apps/api

EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && uvicorn orbitalguard_api.main:app --host 0.0.0.0 --port 8000"]
