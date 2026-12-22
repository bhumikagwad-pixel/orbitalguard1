"""Pure domain schemas for the OrbitalGuard astrodynamics core."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, Field, field_validator, model_validator

from orbitalguard_core.constants import (
    ADVISORY_NOTICE,
    DEFAULT_HARD_BODY_RADIUS_M,
    DEFAULT_PRIORITISATION_WEIGHTS,
)


def ensure_utc(dt: datetime) -> datetime:
    """Normalize a datetime to timezone-aware UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class ObjectType(StrEnum):
    PAYLOAD = "PAYLOAD"
    DEBRIS = "DEBRIS"
    ROCKET_BODY = "ROCKET_BODY"
    UNKNOWN = "UNKNOWN"


class SourceFormat(StrEnum):
    OMM_JSON = "omm_json"
    OMM_CSV = "omm_csv"
    OMM_XML = "omm_xml"
    TLE = "tle"
    CDM_JSON = "cdm_json"


class UncertaintyMode(StrEnum):
    COVARIANCE_AVAILABLE = "COVARIANCE_AVAILABLE"
    PROXY_ONLY = "PROXY_ONLY"


class RejectionRecord(BaseModel):
    line_number: int = Field(ge=1)
    raw_identifier: str | None = None
    reason: str
    raw_snippet: str | None = None


class OrbitalElementRecord(BaseModel):
    norad_id: int = Field(gt=0, description="Catalog ID (supports 6+ digit NORAD IDs)")
    object_name: str = Field(min_length=1)
    intl_designator: str = ""
    object_type: ObjectType = ObjectType.UNKNOWN
    country_code: str | None = None
    epoch_utc: datetime
    mean_motion_rev_day: float = Field(gt=0.0)
    eccentricity: float = Field(ge=0.0, lt=1.0)
    inclination_deg: float = Field(ge=0.0, le=180.0)
    ra_of_asc_node_deg: float = Field(ge=0.0, lt=360.0)
    arg_of_pericenter_deg: float = Field(ge=0.0, lt=360.0)
    mean_anomaly_deg: float = Field(ge=0.0, lt=360.0)
    bstar: float = 0.0
    mean_motion_dot: float = 0.0
    mean_motion_ddot: float = 0.0
    ephemeris_type: int = 0
    classification_type: str = "U"
    element_set_no: int = 999
    rev_at_epoch: int = 0
    semi_major_axis_km: float = Field(gt=0.0)
    apogee_km: float
    perigee_km: float
    source_format: SourceFormat
    raw_payload: dict[str, Any] | str
    tle_line1: str | None = None
    tle_line2: str | None = None

    @field_validator("epoch_utc")
    @classmethod
    def _validate_utc(cls, value: datetime) -> datetime:
        return ensure_utc(value)


class IngestionResult(BaseModel):
    source_name: str
    source_format: SourceFormat
    sha256_hash: str
    retrieved_at: datetime
    accepted_count: int
    rejected_count: int
    records: list[OrbitalElementRecord]
    rejection_report: list[RejectionRecord]
    advisory_notice: str = ADVISORY_NOTICE

    @field_validator("retrieved_at")
    @classmethod
    def _validate_retrieved_at(cls, value: datetime) -> datetime:
        return ensure_utc(value)


class CovarianceRecord(BaseModel):
    norad_id: int = Field(gt=0)
    epoch_utc: datetime
    reference_frame: str = "TEME"
    matrix: list[list[float]]
    hard_body_radius_m: float = Field(default=DEFAULT_HARD_BODY_RADIUS_M / 2.0, gt=0.0)
    cdm_id: str | None = None

    @field_validator("epoch_utc")
    @classmethod
    def _validate_epoch(cls, value: datetime) -> datetime:
        return ensure_utc(value)

    @field_validator("matrix")
    @classmethod
    def _validate_dimensions(cls, value: list[list[float]]) -> list[list[float]]:
        if len(value) not in (3, 6):
            raise ValueError("Covariance matrix must be 3x3 or 6x6")
        dim = len(value)
        for row in value:
            if len(row) != dim:
                raise ValueError(f"Covariance matrix row length {len(row)} != {dim}")
        return value


@dataclass
class PropagationBatchResult:
    """Vectorized TEME/UTC propagation output across an object catalog."""

    times_utc: list[datetime]
    jd: NDArray[np.float64]
    fr: NDArray[np.float64]
    norad_ids: list[int]
    positions_km: NDArray[np.float64]
    velocities_km_s: NDArray[np.float64]
    error_codes: NDArray[np.int32]
    valid_mask: NDArray[np.bool_]
    failed_objects: dict[int, str]


class RICMiss(BaseModel):
    radial_km: float
    in_track_km: float
    cross_track_km: float


class ConjunctionCandidate(BaseModel):
    object_a_norad_id: int
    object_b_norad_id: int
    object_a_name: str
    object_b_name: str
    tca_utc: datetime
    miss_distance_km: float = Field(ge=0.0)
    relative_velocity_km_s: float = Field(ge=0.0)
    ric_miss: RICMiss
    position_a_km: list[float]
    velocity_a_km_s: list[float]
    position_b_km: list[float]
    velocity_b_km_s: list[float]
    coarse_hits: int = 1

    @field_validator("tca_utc")
    @classmethod
    def _validate_tca(cls, value: datetime) -> datetime:
        return ensure_utc(value)


class QualityFlags(BaseModel):
    stale_data_flag: bool
    drag_sensitivity_flag: bool
    covariance_available: bool
    covariance_rejected_reason: str | None = None
    watchlist_hit: bool = False


class UncertaintyAssessment(BaseModel):
    uncertainty_mode: UncertaintyMode
    formal_pc: float | None = None
    proxy_uncertainty_index: float = Field(ge=0.0, le=1.0)
    element_age_hours_a: float
    element_age_hours_b: float
    max_element_age_hours: float
    propagation_horizon_hours: float
    quality_flags: QualityFlags
    hard_body_radius_m: float | None = None
    caveat: str

    @model_validator(mode="after")
    def _enforce_no_fabricated_pc(self) -> UncertaintyAssessment:
        if self.uncertainty_mode == UncertaintyMode.PROXY_ONLY and self.formal_pc is not None:
            raise ValueError("formal_pc MUST be None when uncertainty_mode is PROXY_ONLY")
        if (
            self.uncertainty_mode == UncertaintyMode.COVARIANCE_AVAILABLE
            and self.formal_pc is None
        ):
            raise ValueError(
                "formal_pc MUST be present when uncertainty_mode is COVARIANCE_AVAILABLE"
            )
        return self


class PrioritisationWeights(BaseModel):
    miss_distance: float = Field(default=DEFAULT_PRIORITISATION_WEIGHTS["miss_distance"], ge=0.0)
    relative_velocity: float = Field(
        default=DEFAULT_PRIORITISATION_WEIGHTS["relative_velocity"], ge=0.0
    )
    element_age: float = Field(default=DEFAULT_PRIORITISATION_WEIGHTS["element_age"], ge=0.0)
    propagation_horizon: float = Field(
        default=DEFAULT_PRIORITISATION_WEIGHTS["propagation_horizon"], ge=0.0
    )
    covariance_missing: float = Field(
        default=DEFAULT_PRIORITISATION_WEIGHTS["covariance_missing"], ge=0.0
    )
    asset_criticality: float = Field(
        default=DEFAULT_PRIORITISATION_WEIGHTS["asset_criticality"], ge=0.0
    )

    def normalized(self) -> PrioritisationWeights:
        total = (
            self.miss_distance
            + self.relative_velocity
            + self.element_age
            + self.propagation_horizon
            + self.covariance_missing
            + self.asset_criticality
        )
        if total <= 0.0:
            raise ValueError("Sum of prioritisation weights must be strictly positive")
        return PrioritisationWeights(
            miss_distance=self.miss_distance / total,
            relative_velocity=self.relative_velocity / total,
            element_age=self.element_age / total,
            propagation_horizon=self.propagation_horizon / total,
            covariance_missing=self.covariance_missing / total,
            asset_criticality=self.asset_criticality / total,
        )


class FactorContribution(BaseModel):
    factor_name: str
    raw_value: float | bool | str
    normalized_value: float = Field(ge=0.0, le=1.0)
    weight: float = Field(ge=0.0, le=1.0)
    contribution_points: float = Field(ge=0.0, le=100.0)


class PriorityAssessment(BaseModel):
    priority_score: float = Field(ge=0.0, le=100.0)
    priority_rank: int = Field(ge=1)
    factor_breakdown: list[FactorContribution]
    explanation_text: str


class AssessedConjunctionEvent(BaseModel):
    event_key: str
    candidate: ConjunctionCandidate
    uncertainty: UncertaintyAssessment
    priority: PriorityAssessment
    advisory_notice: str = ADVISORY_NOTICE


class BaselineComparisonMetrics(BaseModel):
    baseline_name: str
    spearman_vs_proposed: float | None = None
    spearman_p_value: float | None = None
    top_k_overlap: dict[int, int]
    top_k_stale_promoted: dict[int, int]
    top_k_high_uncertainty_promoted: dict[int, int]
    rank_map: dict[str, int]


class SeparationPoint(BaseModel):
    timestamp_utc: str
    offset_seconds: float
    distance_km: float
    relative_velocity_km_s: float


class GeodeticPoint(BaseModel):
    lat_deg: float
    lon_deg: float
    alt_km: float
    country_name: str | None = None
    region_label: str
    nearest_country: str | None = None
    nearest_country_km: float | None = None


class EncounterGeometry(BaseModel):
    tca_utc: str
    object_a_norad_id: int
    object_b_norad_id: int
    tca_position_a_km: list[float]
    tca_position_b_km: list[float]
    tca_geodetic: GeodeticPoint
    gmst_rad_at_tca: float
    surface_nadir_a_km: list[float]
    separation_series: list[SeparationPoint]
    window_gmst_rad: list[float]
    window_geodetic_a: list[GeodeticPoint]
    window_trajectory_a_km: list[list[float]]
    window_trajectory_b_km: list[list[float]]
    orbit_path_a_km: list[list[float]]
    orbit_path_b_km: list[list[float]]
