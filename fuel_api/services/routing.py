"""OSRM routing with a database cache: one free-API call per new route."""

import hashlib
import math
import os
import time
from dataclasses import dataclass

import requests
from django.db import OperationalError, transaction

from fuel_api.models import RouteCache

CONNECT_TIMEOUT = float(os.getenv("ROUTING_CONNECT_TIMEOUT", "5"))
READ_TIMEOUT = float(os.getenv("ROUTING_READ_TIMEOUT", "25"))
TIMEOUT = (CONNECT_TIMEOUT, READ_TIMEOUT)
MILES_PER_METRE = 0.0006213711922373339


@dataclass
class RouteResult:
    """Distance, duration and full GeoJSON geometry for one driving route."""

    distance_miles: float
    duration_minutes: float
    coordinates: list
    provider: str


def _cache_key(lat1: float, lon1: float, lat2: float, lon2: float) -> str:
    """Stable key for an ordered coordinate pair at five-decimal precision."""
    raw = f"{lat1:.5f},{lon1:.5f};{lat2:.5f},{lon2:.5f}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _valid_result(distance: float, duration: float, coordinates) -> bool:
    """Reject malformed or non-finite routing payloads before they reach the API."""
    return (
        math.isfinite(distance)
        and distance > 0
        and math.isfinite(duration)
        and duration >= 0
        and isinstance(coordinates, list)
        and len(coordinates) >= 2
    )


def _read_cached_route(key: str):
    """Read the cache with a short retry for transient SQLite write locks."""
    for attempt in range(4):
        try:
            return RouteCache.objects.filter(cache_key=key).first()
        except OperationalError as exc:
            if "locked" not in str(exc).lower() or attempt == 3:
                raise
            time.sleep(0.05 * (attempt + 1))
    return None


def get_route(lat1: float, lon1: float, lat2: float, lon2: float) -> RouteResult:
    """Return a cached route or fetch it once from OSRM and persist it."""
    key = _cache_key(lat1, lon1, lat2, lon2)
    cached = _read_cached_route(key)
    if cached:
        if not _valid_result(
            cached.distance_miles, cached.duration_minutes, cached.geometry
        ):
            raise ValueError("Cached route geometry is invalid")
        return RouteResult(
            distance_miles=cached.distance_miles,
            duration_minutes=cached.duration_minutes,
            coordinates=cached.geometry,
            provider="cache:osrm",
        )

    base = os.getenv("OSRM_BASE_URL", "https://router.project-osrm.org").rstrip("/")
    url = f"{base}/route/v1/driving/{lon1},{lat1};{lon2},{lat2}"
    response = requests.get(
        url,
        params={
            "overview": "full",
            "geometries": "geojson",
            "steps": "false",
            "alternatives": "false",
        },
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("code") != "Ok" or not payload.get("routes"):
        raise ValueError(f"Routing failed: {payload.get('code', 'unknown')}")

    route = payload["routes"][0]
    distance = float(route["distance"]) * MILES_PER_METRE
    duration = float(route["duration"]) / 60.0
    coordinates = route["geometry"]["coordinates"]
    if not _valid_result(distance, duration, coordinates):
        raise ValueError("Routing service returned an invalid route")

    # get_or_create is race-safe: a concurrent request that wrote the same key
    # first cannot create a duplicate. SQLite can still raise a transient
    # "database is locked" error, so retry briefly before surfacing a 500.
    for attempt in range(3):
        try:
            with transaction.atomic():
                RouteCache.objects.get_or_create(
                    cache_key=key,
                    defaults={
                        "geometry": coordinates,
                        "distance_miles": distance,
                        "duration_minutes": duration,
                        "provider": "osrm",
                    },
                )
            break
        except OperationalError as exc:
            if "locked" not in str(exc).lower():
                raise
            if attempt == 2:
                if RouteCache.objects.filter(cache_key=key).exists():
                    break
                raise
            time.sleep(0.05 * (attempt + 1))
    return RouteResult(distance, duration, coordinates, "osrm")
