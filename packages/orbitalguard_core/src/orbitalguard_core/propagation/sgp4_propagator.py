"""Vectorized SGP4 SatrecArray propagator in TEME / UTC."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

import numpy as np
from numpy.typing import NDArray
from sgp4 import omm
from sgp4.api import SGP4_ERRORS, WGS72, Satrec, SatrecArray, jday

from orbitalguard_core.constants import EARTH_ROTATION_RAD_S
from orbitalguard_core.schemas import OrbitalElementRecord, PropagationBatchResult, ensure_utc


def datetime_to_jd_fr(dt: datetime) -> tuple[float, float]:
    """Convert UTC datetime to SGP4 (jd, fr) Julian Date components."""
    utc_dt = ensure_utc(dt)
    sec = utc_dt.second + utc_dt.microsecond / 1_000_000.0
    jd, fr = jday(utc_dt.year, utc_dt.month, utc_dt.day, utc_dt.hour, utc_dt.minute, sec)
    return float(jd), float(fr)


def build_time_grid(
    start_time_utc: datetime,
    end_time_utc: datetime,
    step_seconds: int = 60,
) -> tuple[list[datetime], NDArray[np.float64], NDArray[np.float64]]:
    """Construct a uniform UTC time grid and corresponding SGP4 (jd, fr) arrays."""
    if step_seconds <= 0:
        raise ValueError(f"step_seconds must be positive, got {step_seconds}")
    start_utc = ensure_utc(start_time_utc)
    end_utc = ensure_utc(end_time_utc)
    if end_utc <= start_utc:
        raise ValueError("end_time_utc must be strictly after start_time_utc")

    total_seconds = (end_utc - start_utc).total_seconds()
    n_steps = int(math.floor(total_seconds / step_seconds)) + 1
    times: list[datetime] = [
        start_utc + timedelta(seconds=k * step_seconds) for k in range(n_steps)
    ]
    if times[-1] < end_utc:
        times.append(end_utc)

    jds = np.empty(len(times), dtype=np.float64)
    frs = np.empty(len(times), dtype=np.float64)
    for idx, t in enumerate(times):
        jds[idx], frs[idx] = datetime_to_jd_fr(t)
    return times, jds, frs


def build_satrec(record: OrbitalElementRecord) -> Satrec:
    """Initialize an sgp4 Satrec from an OrbitalElementRecord (OMM or TLE)."""
    if record.tle_line1 and record.tle_line2:
        sat = Satrec.twoline2rv(record.tle_line1, record.tle_line2, WGS72)
        return sat

    sat = Satrec()
    epoch_str = record.epoch_utc.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")
    # sgp4's Alpha-5 internal satnum cap is 339999; orbital propagation equations do not
    # depend on satnum, while OrbitalElementRecord retains the true 6+ digit norad_id.
    sgp4_satnum = record.norad_id if record.norad_id <= 339999 else 99999
    fields: dict[str, str] = {
        "OBJECT_NAME": record.object_name,
        "OBJECT_ID": record.intl_designator,
        "EPOCH": epoch_str,
        "MEAN_MOTION": f"{record.mean_motion_rev_day:.10f}",
        "ECCENTRICITY": f"{record.eccentricity:.10f}",
        "INCLINATION": f"{record.inclination_deg:.8f}",
        "RA_OF_ASC_NODE": f"{record.ra_of_asc_node_deg:.8f}",
        "ARG_OF_PERICENTER": f"{record.arg_of_pericenter_deg:.8f}",
        "MEAN_ANOMALY": f"{record.mean_anomaly_deg:.8f}",
        "EPHEMERIS_TYPE": str(record.ephemeris_type),
        "CLASSIFICATION_TYPE": record.classification_type,
        "NORAD_CAT_ID": str(sgp4_satnum),
        "ELEMENT_SET_NO": str(record.element_set_no),
        "REV_AT_EPOCH": str(record.rev_at_epoch),
        "BSTAR": f"{record.bstar:.12e}",
        "MEAN_MOTION_DOT": f"{record.mean_motion_dot:.12e}",
        "MEAN_MOTION_DDOT": f"{record.mean_motion_ddot:.12e}",
    }
    omm.initialize(sat, fields)
    return sat


def propagate_single(
    sat: Satrec,
    dt_utc: datetime,
) -> tuple[int, NDArray[np.float64], NDArray[np.float64]]:
    """Propagate a single Satrec at a UTC timestamp in TEME (km, km/s)."""
    jd, fr = datetime_to_jd_fr(dt_utc)
    err, r, v = sat.sgp4(jd, fr)
    return int(err), np.asarray(r, dtype=np.float64), np.asarray(v, dtype=np.float64)


def propagate_batch(
    records: list[OrbitalElementRecord],
    start_time_utc: datetime,
    end_time_utc: datetime,
    step_seconds: int = 60,
) -> PropagationBatchResult:
    """Vectorized batch propagation using SatrecArray with per-object error tracking."""
    times, jd, fr = build_time_grid(start_time_utc, end_time_utc, step_seconds=step_seconds)
    n_steps = len(times)
    if not records:
        return PropagationBatchResult(
            times_utc=times,
            jd=jd,
            fr=frs_empty() if n_steps == 0 else fr,
            norad_ids=[],
            positions_km=np.empty((0, n_steps, 3), dtype=np.float64),
            velocities_km_s=np.empty((0, n_steps, 3), dtype=np.float64),
            error_codes=np.empty((0, n_steps), dtype=np.int32),
            valid_mask=np.empty((0, n_steps), dtype=bool),
            failed_objects={},
        )

    satrecs: list[Satrec] = []
    norad_ids: list[int] = []
    init_failures: dict[int, str] = {}
    valid_indices: list[int] = []

    for idx, rec in enumerate(records):
        norad_ids.append(rec.norad_id)
        try:
            sat = build_satrec(rec)
            satrecs.append(sat)
            valid_indices.append(idx)
        except Exception as exc:
            init_failures[rec.norad_id] = f"Satrec initialization failed: {exc}"

    n_objects = len(records)
    positions = np.full((n_objects, n_steps, 3), np.nan, dtype=np.float64)
    velocities = np.full((n_objects, n_steps, 3), np.nan, dtype=np.float64)
    error_codes = np.full((n_objects, n_steps), -1, dtype=np.int32)

    if satrecs:
        sat_array = SatrecArray(satrecs)
        errs, rs, vs = sat_array.sgp4(jd, fr)
        errs_arr = np.asarray(errs, dtype=np.int32)
        rs_arr = np.asarray(rs, dtype=np.float64)
        vs_arr = np.asarray(vs, dtype=np.float64)

        for local_i, orig_i in enumerate(valid_indices):
            error_codes[orig_i] = errs_arr[local_i]
            positions[orig_i] = rs_arr[local_i]
            velocities[orig_i] = vs_arr[local_i]

    finite_mask = np.all(np.isfinite(positions), axis=-1) & np.all(np.isfinite(velocities), axis=-1)
    valid_mask = (error_codes == 0) & finite_mask

    failed_objects: dict[int, str] = dict(init_failures)
    for obj_i, nid in enumerate(norad_ids):
        if nid in failed_objects:
            continue
        bad_steps = error_codes[obj_i][~valid_mask[obj_i]]
        if bad_steps.size > 0:
            unique_codes = sorted({int(c) for c in bad_steps})
            reasons = [SGP4_ERRORS.get(c, f"SGP4 error code {c}") for c in unique_codes]
            failed_objects[nid] = (
                f"{bad_steps.size}/{n_steps} invalid steps ({'; '.join(reasons)})"
            )

    return PropagationBatchResult(
        times_utc=times,
        jd=jd,
        fr=fr,
        norad_ids=norad_ids,
        positions_km=positions,
        velocities_km_s=velocities,
        error_codes=error_codes,
        valid_mask=valid_mask,
        failed_objects=failed_objects,
    )


def frs_empty() -> NDArray[np.float64]:  # pragma: no cover
    return np.empty((0,), dtype=np.float64)


def gmst_rad_from_jd(jd: float, fr: float) -> float:
    """Compute Greenwich Mean Sidereal Time (rad) using IAU 1982 / Vallado approximation."""
    tut1 = ((jd - 2451545.0) + fr) / 36525.0
    gmst_sec = (
        67310.54841
        + (876600.0 * 3600.0 + 8640184.812866) * tut1
        + 0.093104 * (tut1**2)
        - 6.2e-6 * (tut1**3)
    )
    gmst_rad = (gmst_sec % 86400.0) * (2.0 * math.pi / 86400.0)
    return gmst_rad


def teme_to_ecef(
    r_teme_km: NDArray[np.float64],
    v_teme_km_s: NDArray[np.float64] | None,
    dt_utc: datetime,
) -> tuple[NDArray[np.float64], NDArray[np.float64] | None]:
    """Rotate TEME position/velocity vectors to ECEF solely for ground-track overlays."""
    jd, fr = datetime_to_jd_fr(dt_utc)
    theta = gmst_rad_from_jd(jd, fr)
    cos_t = math.cos(theta)
    sin_t = math.sin(theta)
    rot = np.array(
        [
            [cos_t, sin_t, 0.0],
            [-sin_t, cos_t, 0.0],
            [0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )
    r_ecef = rot @ np.asarray(r_teme_km, dtype=np.float64)
    if v_teme_km_s is None:
        return r_ecef, None
    omega = np.array([0.0, 0.0, EARTH_ROTATION_RAD_S], dtype=np.float64)
    v_rot = rot @ np.asarray(v_teme_km_s, dtype=np.float64)
    v_ecef = v_rot - np.cross(omega, r_ecef)
    return r_ecef, v_ecef
