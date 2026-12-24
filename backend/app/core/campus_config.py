"""Canonical Zeal Narhe Campus coordinate configuration (single source of truth).

NOTE: Confirm the exact Google Maps pin for Zeal Main Canteen and each hostel
gate on-site before production launch and update these values here only.
"""

from __future__ import annotations

from typing import Any

CAMPUS_NAME = "Zeal College Campus, Narhe, Pune"

CAMPUS_DEFAULT_LAT: float = 18.4485
CAMPUS_DEFAULT_LNG: float = 73.8267

CANTEEN_DEFAULT_LAT: float = 18.4485
CANTEEN_DEFAULT_LNG: float = 73.8267

CAMPUS_DROP_DEFAULT_LAT: float = 18.4482
CAMPUS_DROP_DEFAULT_LNG: float = 73.8265

CAMPUS_MAX_DELIVERY_RADIUS_METERS: int = 2000
CAMPUS_BATCH_RADIUS_METERS: int = 500

CAMPUS_HOSTEL_COORDINATES: dict[str, tuple[float, float]] = {
    "Hostel Block A": (18.4485, 73.8267),
    "Hostel Block B": (18.4489, 73.8271),
    "Hostel Block C": (18.4481, 73.8263),
    "Boys Hostel 1 Gate": (18.4482, 73.8265),
    "Boys Hostel 2 Gate": (18.4488, 73.8270),
    "Girls Hostel Reception": (18.4475, 73.8258),
    "Central Library Porch": (18.4490, 73.8260),
    "Engineering Building Front": (18.4495, 73.8265),
    "Zeal Polytechnic Lawn": (18.4480, 73.8275),
    "Zeal Main Canteen Pickup": (CANTEEN_DEFAULT_LAT, CANTEEN_DEFAULT_LNG),
}


def is_valid_lat_lng(lat: Any, lng: Any) -> bool:
    """Returns True if lat/lng are finite numbers within valid WGS84 ranges."""
    try:
        lat_f = float(lat)
        lng_f = float(lng)
    except (TypeError, ValueError):
        return False
    return -90.0 <= lat_f <= 90.0 and -180.0 <= lng_f <= 180.0


def build_geo_point(lat: Any, lng: Any) -> dict[str, Any] | None:
    """Builds a valid GeoJSON Point ([longitude, latitude]) or returns None."""
    if not is_valid_lat_lng(lat, lng):
        return None
    return {
        "type": "Point",
        "coordinates": [float(lng), float(lat)],
    }
