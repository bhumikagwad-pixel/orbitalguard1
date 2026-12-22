"""Tests for WGS84 geodetic conversions, GMST alignment, and country/ocean lookup."""

from __future__ import annotations

import math
from datetime import UTC, datetime

import numpy as np

from orbitalguard_core.propagation import (
    ecef_to_geodetic,
    gmst_rad_utc,
    lookup_country_or_ocean,
    teme_to_geodetic,
)


def test_ecef_and_teme_geodetic_alignment() -> None:
    dt = datetime(2026, 12, 7, 12, 0, 0, tzinfo=UTC)
    theta = gmst_rad_utc(dt)

    # Point on Greenwich equator at 500 km altitude in TEME
    r_km = 6378.137 + 500.0
    r_teme = np.array([r_km * math.cos(theta), r_km * math.sin(theta), 0.0])
    lat, lon, alt = teme_to_geodetic(r_teme, dt)
    assert abs(lat) < 1e-6
    assert abs(lon) < 1e-6
    assert abs(alt - 500.0) < 0.05

    # North Pole check
    lat_n, _, alt_n = ecef_to_geodetic(np.array([0.0, 0.0, 6356.752314 + 400.0]))
    assert math.isclose(lat_n, 90.0, abs_tol=1e-6)
    assert math.isclose(alt_n, 400.0, abs_tol=0.05)


def test_country_and_ocean_lookup() -> None:
    # New Delhi, India (28.61 N, 77.21 E)
    country_in, label_in, _, dist_in = lookup_country_or_ocean(28.61, 77.21)
    assert country_in == "India"
    assert label_in == "Over India"
    assert dist_in == 0.0

    # Central USA (39.8 N, -98.5 W)
    country_us, _, _, _ = lookup_country_or_ocean(39.8, -98.5)
    assert country_us == "United States of America"

    # Open Pacific Ocean (0.0 N, -150.0 W)
    country_oc, label_oc, nearest, dist_oc = lookup_country_or_ocean(0.0, -150.0)
    assert country_oc is None
    assert "Pacific Ocean" in label_oc
    assert nearest is not None
    assert dist_oc is not None and dist_oc > 500.0
