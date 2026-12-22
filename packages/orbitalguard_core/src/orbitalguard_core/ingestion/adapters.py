"""Pluggable catalog source adapters (CelesTrak OMM, local files, env-gated Space-Track)."""

from __future__ import annotations

import os
import time
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from pathlib import Path

import httpx

from orbitalguard_core.ingestion.parsers import (
    compute_sha256,
    parse_auto,
    parse_omm_csv,
    parse_omm_json,
)
from orbitalguard_core.schemas import IngestionResult, SourceFormat


class CatalogSourceAdapter(ABC):
    """Abstract base interface for orbital catalog ingestion adapters."""

    @abstractmethod
    def fetch(self) -> IngestionResult:
        """Acquire, validate, normalize, and snapshot orbital elements."""


class LocalFileAdapter(CatalogSourceAdapter):
    """Ingests local OMM (JSON/CSV/XML) or TLE files from disk or raw payloads."""

    def __init__(
        self,
        path: str | Path | None = None,
        content: str | bytes | None = None,
        source_name: str | None = None,
        explicit_format: SourceFormat | None = None,
        deduplicate: bool = True,
    ) -> None:
        if path is None and content is None:
            raise ValueError("Either path or content must be provided to LocalFileAdapter")
        self.path = Path(path) if path is not None else None
        self.content = content
        default_name = self.path.name if self.path is not None else "local_upload"
        self.source_name = source_name or default_name
        self.explicit_format = explicit_format
        self.deduplicate = deduplicate

    def fetch(self) -> IngestionResult:
        raw: str | bytes
        if self.content is not None:
            raw = self.content
        elif self.path is not None:
            raw = self.path.read_bytes()
        else:  # pragma: no cover
            raise RuntimeError("No input source available")
        return parse_auto(
            raw,
            source_name=self.source_name,
            explicit_format=self.explicit_format,
            retrieved_at=datetime.now(UTC),
            deduplicate=self.deduplicate,
        )


class CelestrakOMMAdapter(CatalogSourceAdapter):
    """Fetches CelesTrak GP OMM JSON/CSV catalogs with ETag caching and exponential backoff."""

    BASE_URL = "https://celestrak.org/NORAD/elements/gp.php"

    def __init__(
        self,
        group: str = "active",
        output_format: SourceFormat = SourceFormat.OMM_JSON,
        limit: int | None = None,
        timeout_seconds: float = 20.0,
        max_retries: int = 3,
        backoff_base_seconds: float = 1.0,
        etag_cache: dict[str, tuple[str, bytes]] | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        if output_format not in (SourceFormat.OMM_JSON, SourceFormat.OMM_CSV):
            raise ValueError("CelestrakOMMAdapter supports OMM_JSON or OMM_CSV")
        self.group = group
        self.output_format = output_format
        self.limit = limit
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.backoff_base_seconds = backoff_base_seconds
        self.etag_cache: dict[str, tuple[str, bytes]] = etag_cache if etag_cache is not None else {}
        self._external_client = client

    def _build_params(self) -> dict[str, str]:
        fmt_param = "json" if self.output_format == SourceFormat.OMM_JSON else "csv"
        return {"GROUP": self.group, "FORMAT": fmt_param}

    def fetch(self) -> IngestionResult:
        params = self._build_params()
        cache_key = f"{self.group}:{params['FORMAT']}"
        headers: dict[str, str] = {"User-Agent": "OrbitalGuard/0.1.0"}
        cached = self.etag_cache.get(cache_key)
        if cached is not None:
            headers["If-None-Match"] = cached[0]

        owns_client = self._external_client is None
        client = self._external_client or httpx.Client(timeout=self.timeout_seconds)
        raw_bytes: bytes | None = None
        try:
            last_exc: Exception | None = None
            for attempt in range(self.max_retries + 1):
                try:
                    response = client.get(self.BASE_URL, params=params, headers=headers)
                    if response.status_code == 304 and cached is not None:
                        raw_bytes = cached[1]
                        break
                    if response.status_code in (429, 500, 502, 503, 504):
                        raise httpx.HTTPStatusError(
                            f"Transient HTTP {response.status_code} from CelesTrak",
                            request=response.request,
                            response=response,
                        )
                    response.raise_for_status()
                    raw_bytes = response.content
                    etag = response.headers.get("ETag")
                    if etag:
                        self.etag_cache[cache_key] = (etag, raw_bytes)
                    break
                except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                    last_exc = exc
                    if attempt >= self.max_retries:
                        raise RuntimeError(
                            f"CelesTrak fetch failed for group={self.group!r} after "
                            f"{self.max_retries + 1} attempts: {exc}"
                        ) from exc
                    time.sleep(self.backoff_base_seconds * (2**attempt))
            if raw_bytes is None:  # pragma: no cover
                raise RuntimeError(f"CelesTrak returned empty payload: {last_exc}")
        finally:
            if owns_client:
                client.close()

        source_name = f"celestrak:{self.group}"
        retrieved_at = datetime.now(UTC)
        result = (
            parse_omm_json(raw_bytes, source_name=source_name, retrieved_at=retrieved_at)
            if self.output_format == SourceFormat.OMM_JSON
            else parse_omm_csv(raw_bytes, source_name=source_name, retrieved_at=retrieved_at)
        )
        if self.limit is not None and self.limit > 0 and len(result.records) > self.limit:
            limited = result.records[: self.limit]
            result = result.model_copy(
                update={
                    "records": limited,
                    "accepted_count": len(limited),
                    "sha256_hash": compute_sha256(raw_bytes),
                }
            )
        return result


class SpaceTrackAdapter(CatalogSourceAdapter):
    """Optional env-gated Space-Track.org GP OMM adapter (reads credentials from env only)."""

    LOGIN_URL = "https://www.space-track.org/ajaxauth/login"
    GP_QUERY_URL = (
        "https://www.space-track.org/basicspacedata/query/class/gp/"
        "decay_date/null-val/epoch/%3Enow-30/orderby/NORAD_CAT_ID/format/json"
    )

    def __init__(
        self,
        username_env: str = "SPACETRACK_USERNAME",
        password_env: str = "SPACETRACK_PASSWORD",
        limit: int = 500,
        timeout_seconds: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.username = os.getenv(username_env, "").strip()
        self.password = os.getenv(password_env, "").strip()
        self.limit = limit
        self.timeout_seconds = timeout_seconds
        self._external_client = client

    def is_configured(self) -> bool:
        return bool(self.username and self.password)

    def fetch(self) -> IngestionResult:
        if not self.is_configured():
            raise RuntimeError(
                "SpaceTrackAdapter is disabled: SPACETRACK_USERNAME and SPACETRACK_PASSWORD "
                "environment variables are required."
            )

        owns_client = self._external_client is None
        client = self._external_client or httpx.Client(timeout=self.timeout_seconds)
        try:
            login_resp = client.post(
                self.LOGIN_URL,
                data={"identity": self.username, "password": self.password},
            )
            login_resp.raise_for_status()
            query_url = (
                f"{self.GP_QUERY_URL}/limit/{self.limit}"
                if self.limit > 0
                else self.GP_QUERY_URL
            )
            data_resp = client.get(query_url)
            data_resp.raise_for_status()
            return parse_omm_json(
                data_resp.content,
                source_name="spacetrack:gp",
                retrieved_at=datetime.now(UTC),
            )
        finally:
            if owns_client:
                client.close()
