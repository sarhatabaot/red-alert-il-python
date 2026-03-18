"""
red_alert_il.geo
----------------
Offline GPS → city matching using the haversine formula.
No external API calls — works entirely from the cached city store.

Note: oref.org.il's city list does not include lat/lon directly.
We derive approximate coordinates from the city's area/region centroid
when precise per-city coordinates are unavailable. For precise lookups,
users can supply their own coordinate mapping via OrefClient.
"""

from __future__ import annotations

import math
from typing import Any


# ---------------------------------------------------------------------------
# Known region centroids (lat, lon) — used as fallback when a city's
# exact coordinates are unknown.  Covers all oref alert regions.
# ---------------------------------------------------------------------------

REGION_CENTROIDS: dict[str, tuple[float, float]] = {
    "גליל עליון":         (33.00, 35.50),
    "גליל תחתון":         (32.75, 35.35),
    "חיפה":               (32.82, 35.00),
    "כרמל":               (32.70, 34.97),
    "מנשה ועמקים":        (32.55, 35.10),
    "שרון":               (32.30, 34.90),
    "גוש דן":             (32.05, 34.80),
    "ירושלים":            (31.77, 35.22),
    "שפלה":               (31.75, 34.95),
    "דרום":               (31.25, 34.80),
    "נגב":                (30.80, 34.70),
    "ערבה":               (30.00, 35.00),
    "בקעת הירדן":         (32.10, 35.55),
    "גולן":               (33.00, 35.75),
    "עוטף עזה":           (31.40, 34.50),
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return the great-circle distance in kilometres between two points."""
    R = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def cities_within_radius(
    lat: float,
    lon: float,
    radius_km: float,
    city_store_data: dict[str, dict[str, Any]],
    coord_overrides: dict[str, tuple[float, float]] | None = None,
) -> list[str]:
    """
    Return Hebrew city names whose coordinates fall within *radius_km* of
    the given GPS point.

    Parameters
    ----------
    lat, lon        : GPS coordinates of the point of interest
    radius_km       : Search radius in kilometres
    city_store_data : The full dict from CityStore.get_all()
    coord_overrides : Optional dict of ``{name_he: (lat, lon)}`` for cities
                      whose coordinates you want to pin precisely.

    Returns
    -------
    List of Hebrew city names within the radius (may be empty).
    """
    overrides = coord_overrides or {}
    matches: list[str] = []

    for name_he, record in city_store_data.items():
        city_lat, city_lon = _resolve_coords(name_he, record, overrides)
        if city_lat is None or city_lon is None:
            continue
        dist = haversine_km(lat, lon, city_lat, city_lon)
        if dist <= radius_km:
            matches.append(name_he)

    return matches


def nearest_city(
    lat: float,
    lon: float,
    city_store_data: dict[str, dict[str, Any]],
    coord_overrides: dict[str, tuple[float, float]] | None = None,
) -> str | None:
    """Return the Hebrew name of the city closest to the given GPS point."""
    overrides = coord_overrides or {}
    best_name: str | None = None
    best_dist = float("inf")

    for name_he, record in city_store_data.items():
        city_lat, city_lon = _resolve_coords(name_he, record, overrides)
        if city_lat is None or city_lon is None:
            continue
        dist = haversine_km(lat, lon, city_lat, city_lon)
        if dist < best_dist:
            best_dist = dist
            best_name = name_he

    return best_name


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _resolve_coords(
    name_he: str,
    record: dict[str, Any],
    overrides: dict[str, tuple[float, float]],
) -> tuple[float | None, float | None]:
    """Resolve coordinates for a city record, with fallback to region centroid."""
    if name_he in overrides:
        return overrides[name_he]

    # Some oref records include lat/lon directly
    lat = record.get("lat") or record.get("latitude")
    lon = record.get("lon") or record.get("lng") or record.get("longitude")
    if lat is not None and lon is not None:
        try:
            return float(lat), float(lon)
        except (TypeError, ValueError):
            pass

    # Fall back to region centroid
    region = record.get("areaname") or record.get("areaid")
    if region and region in REGION_CENTROIDS:
        return REGION_CENTROIDS[region]

    return None, None
