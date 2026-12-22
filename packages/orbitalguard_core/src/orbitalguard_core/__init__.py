"""Framework-free astrodynamics and conjunction triage core for OrbitalGuard."""

from orbitalguard_core.constants import ADVISORY_NOTICE, SOFTWARE_VERSION
from orbitalguard_core.pipeline import (
    ScreeningPipelineOutput,
    compute_encounter_geometry,
    run_screening_pipeline,
)

__all__ = [
    "ADVISORY_NOTICE",
    "SOFTWARE_VERSION",
    "ScreeningPipelineOutput",
    "compute_encounter_geometry",
    "run_screening_pipeline",
]
