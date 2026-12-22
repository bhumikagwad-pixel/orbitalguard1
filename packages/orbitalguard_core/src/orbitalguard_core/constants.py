"""Centralized astrodynamics, time-system, and operational guardrail constants."""

from __future__ import annotations

SOFTWARE_VERSION: str = "0.1.0"

ADVISORY_NOTICE: str = (
    "Advisory screening output only; not certified for operational collision avoidance."
)

# Coordinate frame & time system conventions (native SGP4 TEME / UTC)
REFERENCE_FRAME: str = "TEME"
TIME_SYSTEM: str = "UTC"

# SGP4 WGS72 physical constants (aligned with sgp4.api.WGS72)
EARTH_RADIUS_KM: float = 6378.135
EARTH_MU_KM3_S2: float = 398600.8
EARTH_ROTATION_RAD_S: float = 7.2921158553e-5

SECONDS_PER_MINUTE: float = 60.0
SECONDS_PER_HOUR: float = 3600.0
SECONDS_PER_DAY: float = 86400.0
MINUTES_PER_DAY: float = 1440.0

# Screening defaults
DEFAULT_STEP_SECONDS: int = 60
MIN_STEP_SECONDS: int = 10
MAX_STEP_SECONDS: int = 300
DEFAULT_SCREENING_THRESHOLD_KM: float = 10.0
ALTITUDE_SHELL_BUFFER_KM: float = 25.0
DEFAULT_DEDUP_WINDOW_SECONDS: float = 600.0

# Uncertainty & quality thresholds
DEFAULT_STALE_THRESHOLD_HOURS: float = 72.0
DEFAULT_LEO_DRAG_ALTITUDE_KM: float = 600.0
DEFAULT_HIGH_BSTAR_THRESHOLD: float = 1e-4
DEFAULT_HARD_BODY_RADIUS_M: float = 20.0

# Default observation-prioritisation weights (sum == 1.0)
DEFAULT_PRIORITISATION_WEIGHTS: dict[str, float] = {
    "miss_distance": 0.30,
    "relative_velocity": 0.15,
    "element_age": 0.20,
    "propagation_horizon": 0.10,
    "covariance_missing": 0.10,
    "asset_criticality": 0.15,
}
