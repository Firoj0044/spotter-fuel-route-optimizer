"""OSRM routing with a database cache: one free-API call per new route."""

import hashlib
import os
from dataclasses import dataclass

import requests
from django.db import transaction

from fuel_api.models import RouteCache

TIMEOUT = (5, 25)
MILES_PER_METRE = 0.0006213711922373339


@dataclass
class RouteResult:
    distance_miles: float
    duration_minutes: float
    coordinates: list
    provider: str


def _cache_key(lat1, lon1, lat2, lon2) -> str:
    raw = f"{lat1:.5f},{lon1:.5f};{lat2:.5f},{lon2:.5f}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def get_route(lat1: float, lon1: float, lat2: float, lon2: float) -> RouteResult:
    key = _cache_key(lat1, lon1, lat2, lon2)
    cached = RouteCache.objects.filter(cache_key=key).first()
    if cached:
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

    with transaction.atomic():
        RouteCache.objects.update_or_create(
            cache_key=key,
            defaults={
                "geometry": coordinates,
                "distance_miles": distance,
                "duration_minutes": duration,
                "provider": "osrm",
            },
        )
    return RouteResult(distance, duration, coordinates, "osrm")
