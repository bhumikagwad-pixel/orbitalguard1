"""WGS84 geodetic conversions, GMST, and Natural Earth country/ocean lookup."""

from __future__ import annotations

import json
import math
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from orbitalguard_core.constants import EARTH_RADIUS_KM
from orbitalguard_core.propagation.sgp4_propagator import (
    datetime_to_jd_fr,
    gmst_rad_from_jd,
    teme_to_ecef,
)
from orbitalguard_core.schemas import GeodeticPoint

_WGS84_A_KM = 6378.137
_WGS84_F = 1.0 / 298.257223563
_WGS84_E2 = _WGS84_F * (2.0 - _WGS84_F)

_DATA_PATH = Path(__file__).resolve().parents[1] / "data" / "countries_110m.geojson"


def gmst_rad_utc(dt_utc: datetime) -> float:
    """Return Greenwich Mean Sidereal Time in radians [0, 2pi) for a UTC datetime."""
    jd, fr = datetime_to_jd_fr(dt_utc)
    return gmst_rad_from_jd(jd, fr)


def ecef_to_geodetic(r_ecef_km: NDArray[np.float64]) -> tuple[float, float, float]:
    """Convert ECEF Cartesian vector (km) to WGS84 (lat_deg, lon_deg, alt_km)."""
    x = float(r_ecef_km[0])
    y = float(r_ecef_km[1])
    z = float(r_ecef_km[2])

    lon_rad = math.atan2(y, x)
    p = math.hypot(x, y)

    if p < 1e-12:
        lat_rad = math.pi / 2.0 if z >= 0.0 else -math.pi / 2.0
        b = _WGS84_A_KM * (1.0 - _WGS84_F)
        alt_km = abs(z) - b
        return math.degrees(lat_rad), math.degrees(lon_rad), alt_km

    lat_rad = math.atan2(z, p * (1.0 - _WGS84_E2))
    for _ in range(5):
        sin_lat = math.sin(lat_rad)
        n = _WGS84_A_KM / math.sqrt(1.0 - _WGS84_E2 * sin_lat * sin_lat)
        alt_km = p / math.cos(lat_rad) - n
        lat_rad = math.atan2(z, p * (1.0 - _WGS84_E2 * n / (n + alt_km)))

    sin_lat = math.sin(lat_rad)
    n = _WGS84_A_KM / math.sqrt(1.0 - _WGS84_E2 * sin_lat * sin_lat)
    alt_km = p / math.cos(lat_rad) - n
    return math.degrees(lat_rad), math.degrees(lon_rad), alt_km


def teme_to_geodetic(
    r_teme_km: NDArray[np.float64],
    dt_utc: datetime,
) -> tuple[float, float, float]:
    """Convert a TEME position vector (km) at UTC time to WGS84 (lat_deg, lon_deg, alt_km)."""
    r_ecef, _ = teme_to_ecef(r_teme_km, None, dt_utc)
    return ecef_to_geodetic(r_ecef)


def surface_nadir_teme(r_teme_km: NDArray[np.float64]) -> list[float]:
    """Project a TEME position radially down onto the mean Earth sphere surface."""
    norm = float(np.linalg.norm(r_teme_km))
    if norm <= 0.0:
        return [EARTH_RADIUS_KM, 0.0, 0.0]
    scale = EARTH_RADIUS_KM / norm
    return [float(r_teme_km[0] * scale), float(r_teme_km[1] * scale), float(r_teme_km[2] * scale)]


def _point_in_ring(lon: float, lat: float, ring: list[list[float]]) -> bool:
    inside = False
    n = len(ring)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        intersects = ((yi > lat) != (yj > lat)) and (
            lon < (xj - xi) * (lat - yi) / ((yj - yi) if (yj - yi) != 0 else 1e-15) + xi
        )
        if intersects:
            inside = not inside
        j = i
    return inside


def _point_in_polygon(lon: float, lat: float, poly_coords: list[list[list[float]]]) -> bool:
    if not poly_coords or not _point_in_ring(lon, lat, poly_coords[0]):
        return False
    return all(not _point_in_ring(lon, lat, hole) for hole in poly_coords[1:])


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


@lru_cache(maxsize=1)
def _load_country_polygons() -> list[tuple[str, tuple[float, float, float, float], list[Any]]]:
    """Load Natural Earth 110m country polygons with precomputed bounding boxes."""
    if not _DATA_PATH.exists():
        return []
    raw = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
    entries: list[tuple[str, tuple[float, float, float, float], list[Any]]] = []
    for feat in raw.get("features", []):
        name = str((feat.get("properties") or {}).get("name") or "").strip()
        geom = feat.get("geometry") or {}
        gtype = geom.get("type")
        coords = geom.get("coordinates") or []
        if not name or not coords:
            continue
        polygons = [coords] if gtype == "Polygon" else coords if gtype == "MultiPolygon" else []
        if not polygons:
            continue

        all_lons: list[float] = []
        all_lats: list[float] = []
        for poly in polygons:
            for ring in poly:
                for pt in ring:
                    all_lons.append(float(pt[0]))
                    all_lats.append(float(pt[1]))
        if not all_lons:
            continue
        bbox = (min(all_lons), min(all_lats), max(all_lons), max(all_lats))
        entries.append((name, bbox, polygons))
    return entries


def _classify_ocean(lat_deg: float, lon_deg: float) -> str:
    if lat_deg >= 66.5:
        return "Arctic Ocean"
    if lat_deg <= -60.0:
        return "Southern Ocean"
    if 20.0 <= lon_deg <= 120.0 and lat_deg <= 30.0:
        return "Indian Ocean"
    if -70.0 <= lon_deg <= 20.0:
        return "North Atlantic Ocean" if lat_deg >= 0.0 else "South Atlantic Ocean"
    return "North Pacific Ocean" if lat_deg >= 0.0 else "South Pacific Ocean"


def lookup_country_or_ocean(
    lat_deg: float,
    lon_deg: float,
) -> tuple[str | None, str, str | None, float | None]:
    """Return (country_name, region_label, nearest_country, nearest_country_km)."""
    # Normalize longitude to [-180, 180]
    norm_lon = ((lon_deg + 180.0) % 360.0) - 180.0
    entries = _load_country_polygons()

    for name, (min_lon, min_lat, max_lon, max_lat), polygons in entries:
        if not (min_lon <= norm_lon <= max_lon and min_lat <= lat_deg <= max_lat):
            continue
        for poly in polygons:
            if _point_in_polygon(norm_lon, lat_deg, poly):
                return name, f"Over {name}", name, 0.0

    # Over international waters / ocean: find nearest country vertex for operator context
    ocean = _classify_ocean(lat_deg, norm_lon)
    nearest_name: str | None = None
    nearest_km = float("inf")
    for name, (min_lon, min_lat, max_lon, max_lat), polygons in entries:
        # Quick lower-bound reject using bbox center/clamp
        clamped_lon = max(min_lon, min(max_lon, norm_lon))
        clamped_lat = max(min_lat, min(max_lat, lat_deg))
        if _haversine_km(lat_deg, norm_lon, clamped_lat, clamped_lon) > nearest_km:
            continue
        for poly in polygons:
            for pt in poly[0]:
                d = _haversine_km(lat_deg, norm_lon, float(pt[1]), float(pt[0]))
                if d < nearest_km:
                    nearest_km = d
                    nearest_name = name

    if nearest_name is not None and math.isfinite(nearest_km):
        rounded_km = round(nearest_km, 1)
        return None, f"{ocean} (~{rounded_km:.0f} km from {nearest_name})", nearest_name, rounded_km
    return None, ocean, None, None


def build_geodetic_point(r_teme_km: NDArray[np.float64], dt_utc: datetime) -> GeodeticPoint:
    """Compute sub-satellite geodetic coordinates and country/ocean label from TEME."""
    lat_deg, lon_deg, alt_km = teme_to_geodetic(r_teme_km, dt_utc)
    country, region, nearest_country, nearest_km = lookup_country_or_ocean(lat_deg, lon_deg)
    return GeodeticPoint(
        lat_deg=round(lat_deg, 4),
        lon_deg=round(lon_deg, 4),
        alt_km=round(alt_km, 2),
        country_name=country,
        region_label=region,
        nearest_country=nearest_country,
        nearest_country_km=nearest_km,
    )
