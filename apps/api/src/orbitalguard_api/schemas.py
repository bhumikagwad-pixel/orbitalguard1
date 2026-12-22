"""Pydantic v2 request and response schemas for the OrbitalGuard REST API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from orbitalguard_core.constants import (
    ADVISORY_NOTICE,
    DEFAULT_SCREENING_THRESHOLD_KM,
    DEFAULT_STALE_THRESHOLD_HOURS,
    DEFAULT_STEP_SECONDS,
)
from orbitalguard_core.schemas import CovarianceRecord, PrioritisationWeights


class APIBaseModel(BaseModel):
    advisory_notice: str = ADVISORY_NOTICE


class CelestrakIngestRequest(BaseModel):
    group: str = Field(default="active", min_length=1, max_length=64)
    limit: int | None = Field(default=250, ge=1, le=20000)


class CelestrakIngestResponse(APIBaseModel):
    job_id: str
    source_id: uuid.UUID
    status: str


class DataSourceOut(APIBaseModel):
    id: uuid.UUID
    source_type: str
    source_name: str
    format: str
    sha256_hash: str
    retrieved_at: datetime
    accepted_count: int
    rejected_count: int
    rejection_report: list[dict[str, Any]]
    status: str
    covariance_count: int = 0
    newest_epoch_utc: datetime | None = None
    oldest_epoch_utc: datetime | None = None
    stale_object_count: int = 0


class DataSourceListResponse(APIBaseModel):
    items: list[DataSourceOut]
    total: int


class OrbitalObjectOut(BaseModel):
    id: uuid.UUID
    norad_id: int
    name: str
    intl_designator: str
    object_type: str
    country_code: str | None = None
    latest_epoch_utc: datetime | None = None
    apogee_km: float | None = None
    perigee_km: float | None = None
    inclination_deg: float | None = None
    bstar: float | None = None
    is_stale: bool = False


class OrbitalObjectListResponse(APIBaseModel):
    items: list[OrbitalObjectOut]
    total: int
    limit: int
    offset: int


class WatchlistCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str = ""
    norad_ids: list[int] = Field(default_factory=list)
    weight_profile: PrioritisationWeights = Field(default_factory=PrioritisationWeights)


class WatchlistUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = None
    norad_ids: list[int] | None = None
    weight_profile: PrioritisationWeights | None = None


class WatchlistOut(APIBaseModel):
    id: uuid.UUID
    name: str
    description: str
    norad_ids: list[int]
    weight_profile: dict[str, float]
    created_at: datetime


class WatchlistListResponse(APIBaseModel):
    items: list[WatchlistOut]
    total: int


class CreateRunRequest(BaseModel):
    source_id: uuid.UUID
    watchlist_id: uuid.UUID | None = None
    start_time_utc: datetime | None = None
    horizon_hours: float = Field(default=24.0, gt=0.0, le=168.0)
    step_seconds: int = Field(default=DEFAULT_STEP_SECONDS, ge=10, le=300)
    threshold_km: float = Field(default=DEFAULT_SCREENING_THRESHOLD_KM, gt=0.0, le=200.0)
    stale_threshold_hours: float = Field(default=DEFAULT_STALE_THRESHOLD_HOURS, gt=0.0, le=720.0)
    watchlist_only: bool = False
    weights: PrioritisationWeights | None = None
    covariances: list[CovarianceRecord] | None = None


class ReplayRunRequest(BaseModel):
    weights: PrioritisationWeights | None = None


class RunQueuedResponse(APIBaseModel):
    run_id: uuid.UUID
    status: str
    stage: str


class RunOut(APIBaseModel):
    id: uuid.UUID
    source_id: uuid.UUID
    source_name: str | None = None
    watchlist_id: uuid.UUID | None = None
    status: str
    stage: str
    start_time_utc: datetime
    end_time_utc: datetime
    step_seconds: int
    threshold_km: float
    config_json: dict[str, Any]
    runtime_ms: float | None = None
    software_version: str
    error_message: str | None = None
    created_at: datetime
    object_count: int = 0
    event_count: int = 0
    uncertainty_mode_coverage: float = 1.0
    explanation_coverage: float = 1.0
    proxy_only_count: int = 0
    covariance_available_count: int = 0
    failed_object_count: int = 0


class RunListResponse(APIBaseModel):
    items: list[RunOut]
    total: int


class ConjunctionEventSummaryOut(BaseModel):
    id: uuid.UUID
    run_id: uuid.UUID
    event_key: str
    object_a_norad_id: int
    object_b_norad_id: int
    object_a_name: str
    object_b_name: str
    object_a_type: str
    object_b_type: str
    tca_utc: datetime
    miss_distance_km: float
    relative_velocity_km_s: float
    ric_miss_json: dict[str, float]
    uncertainty_mode: str
    formal_pc: float | None = None
    proxy_uncertainty_index: float
    max_element_age_hours: float
    propagation_horizon_hours: float
    quality_flags: dict[str, Any]
    priority_score: float
    priority_rank: int
    explanation_text: str
    baseline_ranks: dict[str, int] = Field(default_factory=dict)


class ConjunctionEventListResponse(APIBaseModel):
    items: list[ConjunctionEventSummaryOut]
    total: int
    limit: int
    offset: int


class ConjunctionEventDetailOut(APIBaseModel):
    event: ConjunctionEventSummaryOut
    element_a_epoch_utc: datetime
    element_b_epoch_utc: datetime
    element_age_hours_a: float
    element_age_hours_b: float
    caveat: str
    factor_breakdown: list[dict[str, Any]]
    state_json: dict[str, Any]
    baseline_ranks: dict[str, int]


class GeodeticPointOut(BaseModel):
    lat_deg: float
    lon_deg: float
    alt_km: float
    country_name: str | None = None
    region_label: str
    nearest_country: str | None = None
    nearest_country_km: float | None = None


class EventGeometryOut(APIBaseModel):
    event_id: uuid.UUID
    tca_utc: str
    object_a_norad_id: int
    object_b_norad_id: int
    tca_position_a_km: list[float]
    tca_position_b_km: list[float]
    tca_geodetic: GeodeticPointOut
    gmst_rad_at_tca: float
    surface_nadir_a_km: list[float]
    separation_series: list[dict[str, Any]]
    window_gmst_rad: list[float]
    window_geodetic_a: list[GeodeticPointOut]
    window_trajectory_a_km: list[list[float]]
    window_trajectory_b_km: list[list[float]]
    orbit_path_a_km: list[list[float]]
    orbit_path_b_km: list[list[float]]


class BenchmarkOut(BaseModel):
    baseline_name: str
    spearman_vs_proposed: float | None = None
    spearman_p_value: float | None = None
    top_k_overlap: dict[str, int]
    top_k_stale_promoted: dict[str, int]
    top_k_high_uncertainty_promoted: dict[str, int]
    rank_map: dict[str, int]


class RunBenchmarksResponse(APIBaseModel):
    run_id: uuid.UUID
    benchmarks: list[BenchmarkOut]
    rank_shifts: list[dict[str, Any]]


class AlertRuleCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    watchlist_id: uuid.UUID | None = None
    min_priority_score: float = Field(default=75.0, ge=0.0, le=100.0)
    max_miss_distance_km: float = Field(default=5.0, gt=0.0, le=200.0)
    trigger_on_stale: bool = True
    webhook_url: str | None = None
    is_active: bool = True


class AlertRuleUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    watchlist_id: uuid.UUID | None = None
    min_priority_score: float | None = Field(default=None, ge=0.0, le=100.0)
    max_miss_distance_km: float | None = Field(default=None, gt=0.0, le=200.0)
    trigger_on_stale: bool | None = None
    webhook_url: str | None = None
    is_active: bool | None = None


class AlertRuleOut(APIBaseModel):
    id: uuid.UUID
    name: str
    watchlist_id: uuid.UUID | None = None
    min_priority_score: float
    max_miss_distance_km: float
    trigger_on_stale: bool
    webhook_url: str | None = None
    is_active: bool
    created_at: datetime


class AlertRuleListResponse(APIBaseModel):
    items: list[AlertRuleOut]
    total: int


class AlertDeliveryOut(BaseModel):
    id: uuid.UUID
    rule_id: uuid.UUID
    rule_name: str
    event_id: uuid.UUID
    status: str
    http_status: int | None = None
    triggered_at: datetime
    payload_json: dict[str, Any]


class AlertFeedResponse(APIBaseModel):
    items: list[AlertDeliveryOut]
    total: int
