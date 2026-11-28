"""US-only geocoding.

Stations are sent to the US Census batch endpoint in chunks. User-typed
locations go through Census onelineaddress first, with a throttled Nominatim
fallback. Both successes and failures are cached; coordinates are never
invented.
"""

import csv
import io
import os
import re
import threading
import time
from dataclasses import dataclass

import requests
from django.db import transaction
from django.utils import timezone

from fuel_api.models import FuelStation, GeocodedLocation
from fuel_api.services.fuel_data import US_STATES
from fuel_api.services.geocoding_qc import matched_city_consistent

CENSUS_BATCH_URL = "https://geocoding.geo.census.gov/geocoder/locations/addressbatch"
CENSUS_ONELINE_URL = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
PHOTON_URL = "https://photon.komoot.io/api/"
BENCHMARK = "Public_AR_Current"
TIMEOUT = (5, 20)
BATCH_SIZE = 200
BATCH_RETRIES = 3
BATCH_RETRY_DELAY_SECONDS = 2.0
NOMINATIM_DELAY_SECONDS = 1.1

STATE_NAMES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR",
    "california": "CA", "colorado": "CO", "connecticut": "CT", "delaware": "DE",
    "district of columbia": "DC", "florida": "FL", "georgia": "GA", "hawaii": "HI",
    "idaho": "ID", "illinois": "IL", "indiana": "IN", "iowa": "IA",
    "kansas": "KS", "kentucky": "KY", "louisiana": "LA", "maine": "ME",
    "maryland": "MD", "massachusetts": "MA", "michigan": "MI", "minnesota": "MN",
    "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE",
    "nevada": "NV", "new hampshire": "NH", "new jersey": "NJ",
    "new mexico": "NM", "new york": "NY", "north carolina": "NC",
    "north dakota": "ND", "ohio": "OH", "oklahoma": "OK", "oregon": "OR",
    "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC",
    "south dakota": "SD", "tennessee": "TN", "texas": "TX", "utah": "UT",
    "vermont": "VT", "virginia": "VA", "washington": "WA",
    "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
}

_last_nominatim_call = 0.0
_throttle_lock = threading.Lock()


@dataclass
class Location:
    query: str
    display_name: str
    state: str
    latitude: float
    longitude: float


def _user_agent() -> str:
    return os.getenv(
        "GEOCODER_USER_AGENT",
        "SmartFuelRouteOptimizer/1.0 (contact: hire@example.com)",
    )


def parse_batch_response(text: str) -> dict:
    """Parse a Census ``addressbatch`` CSV into geocoding results.

    The match type (Exact / Non_Exact) and the matched address are preserved so
    the pipeline can distinguish verified rows from low-confidence ones instead
    of silently treating every match as equal.
    """
    results = {}
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 3:
            continue
        record_id = row[0].strip()
        if len(row) >= 6 and row[2].strip().lower().startswith("match"):
            lon, lat = [part.strip() for part in row[5].split(",")[:2]]
            match_type = row[3].strip().lower() if len(row) > 3 else ""
            quality = "non_exact" if "non" in match_type else "exact"
            results[record_id] = {
                "latitude": float(lat),
                "longitude": float(lon),
                "display_name": row[4],
                "matched_address": row[4],
                "match_quality": quality,
                "status": "matched",
                "error": "",
            }
        else:
            results[record_id] = {
                "latitude": None,
                "longitude": None,
                "display_name": "",
                "matched_address": "",
                "match_quality": "",
                "status": "no_match",
                "error": row[2].strip() or "No_Match",
            }
    return results


def geocode_stations(limit: int | None = None) -> dict:
    """Geocode pending stations via Census batch. Already-tried rows are skipped."""
    queryset = FuelStation.objects.filter(geocode_status="pending").order_by("id")
    if limit:
        queryset = queryset[:limit]
    rows = list(queryset.values(
        "id", "address", "city", "state", "geocode_attempts"
    ))
    stats = {"attempted": len(rows), "matched": 0, "no_match": 0, "failed": 0}

    for start in range(0, len(rows), BATCH_SIZE):
        chunk = rows[start:start + BATCH_SIZE]
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        for row in chunk:
            # Census addressbatch requires separate address/city/state/zip
            # columns; the supplied dataset has no zip, so the last is blank.
            writer.writerow([
                row["id"], row["address"], row["city"], row["state"], "",
            ])
        error = ""
        for attempt in range(BATCH_RETRIES):
            try:
                response = requests.post(
                    CENSUS_BATCH_URL,
                    data={"benchmark": BENCHMARK},
                    files={"addressFile": ("addresses.csv", buffer.getvalue(), "text/csv")},
                    headers={"User-Agent": _user_agent()},
                    timeout=TIMEOUT,
                )
                response.raise_for_status()
                results = parse_batch_response(response.text)
                break
            except Exception as exc:  # transient network errors are retried
                error = str(exc)[:500]
                if attempt + 1 < BATCH_RETRIES:
                    time.sleep(BATCH_RETRY_DELAY_SECONDS * (attempt + 1))
        else:
            for row in chunk:
                FuelStation.objects.filter(id=row["id"]).update(
                    geocode_status="failed", geocode_error=error
                )
            stats["failed"] += len(chunk)
            continue

        updates = []
        now = timezone.now()
        for row in chunk:
            result = results.get(str(row["id"]), {
                "latitude": None, "longitude": None, "display_name": "",
                "matched_address": "", "match_quality": "",
                "status": "failed", "error": "missing batch result",
            })
            status = result["status"]
            quality = result["match_quality"]
            matched_address = result["matched_address"]
            if status == "matched" and quality == "exact":
                if matched_city_consistent(
                    matched_address, row["city"], row["state"]
                ) is False:
                    status, quality = "ambiguous", "city_mismatch"
            elif status != "matched":
                quality, matched_address = "", ""
            updates.append(FuelStation(
                id=row["id"],
                latitude=result["latitude"],
                longitude=result["longitude"],
                geocode_status=status,
                geocode_error=result["error"][:500],
                geocode_provider="US Census Batch",
                match_quality=quality,
                matched_address=str(matched_address)[:300],
                geocode_attempts=(row["geocode_attempts"] or 0) + 1,
                geocoded_at=now,
            ))
            stats[status] = stats.get(status, 0) + 1
        with transaction.atomic():
            FuelStation.objects.bulk_update(
                updates,
                [
                    "latitude", "longitude", "geocode_status", "geocode_error",
                    "geocode_provider", "match_quality", "matched_address",
                    "geocode_attempts", "geocoded_at",
                ],
            )
    return stats


def _state_from_address(address: dict) -> str:
    for key in ("state", "state_district", "region"):
        value = str(address.get(key, "")).strip()
        if value.upper() in US_STATES:
            return value.upper()
        if value.lower() in STATE_NAMES:
            return STATE_NAMES[value.lower()]
    return ""


def _throttle_public_geocoder():
    """Photon and Nominatim ask callers to stay near one request per second."""
    global _last_nominatim_call
    with _throttle_lock:
        wait = NOMINATIM_DELAY_SECONDS - (time.monotonic() - _last_nominatim_call)
        if wait > 0:
            time.sleep(wait)
        _last_nominatim_call = time.monotonic()


def _photon(query: str) -> Location | None:
    """Photon's free OSM search resolves city/state inputs without an API key."""
    _throttle_public_geocoder()
    response = requests.get(
        PHOTON_URL,
        params={"q": query, "limit": 1},
        headers={"User-Agent": _user_agent()},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    features = response.json().get("features", [])
    if not features:
        return None
    feature = features[0]
    properties = feature.get("properties", {})
    if str(properties.get("countrycode", "")).upper() != "US":
        return None
    state = _state_from_address(properties)
    if not state:
        return None
    longitude, latitude = feature["geometry"]["coordinates"][:2]
    display_name = ", ".join(filter(None, [
        str(properties.get("name", "")), str(properties.get("city", "")), state,
    ]))
    return Location(
        query=query,
        display_name=display_name,
        state=state,
        latitude=float(latitude),
        longitude=float(longitude),
    )


def _nominatim(query: str) -> Location | None:
    _throttle_public_geocoder()
    response = requests.get(
        NOMINATIM_URL,
        params={"q": query, "format": "json", "limit": 1},
        headers={"User-Agent": "SmartFuelRouteOptimizer/1.0"},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    items = response.json()
    if not items:
        return None
    item = items[0]
    address = item.get("address", {})
    if str(address.get("country_code", "")).lower() != "us":
        return None
    state = _state_from_address(address)
    if not state:
        return None
    return Location(
        query=query,
        display_name=str(item.get("display_name", "")),
        state=state,
        latitude=float(item["lat"]),
        longitude=float(item["lon"]),
    )


def geocode_location(query: str) -> Location:
    """Resolve a user location to USA coordinates, using the success/failure cache."""
    query = str(query or "").strip()
    if not query:
        raise ValueError("Location is required")

    cached = GeocodedLocation.objects.filter(query=query).first()
    if cached:
        if cached.status == "matched":
            return Location(query, cached.display_name, cached.state,
                            cached.latitude, cached.longitude)
        raise ValueError(cached.error or "Could not resolve location to a USA address")

    error = "Could not resolve location to a USA address"
    census_query = re.sub(r",?\s*USA\s*$", "", query, flags=re.IGNORECASE).strip() or query
    try:
        response = requests.get(
            CENSUS_ONELINE_URL,
            params={"address": census_query, "benchmark": BENCHMARK, "format": "json"},
            headers={"User-Agent": _user_agent()},
            timeout=TIMEOUT,
        )
        response.raise_for_status()
        for match in response.json().get("result", {}).get("addressMatches", []):
            components = match.get("addressComponents", {})
            state = str(components.get("state", "")).strip().upper()
            if state not in US_STATES:
                continue
            coordinates = match.get("coordinates", {})
            location = Location(
                query=query,
                display_name=str(match.get("matchedAddress", query)),
                state=state,
                latitude=float(coordinates["y"]),
                longitude=float(coordinates["x"]),
            )
            GeocodedLocation.objects.update_or_create(
                query=query,
                defaults={
                    "display_name": location.display_name,
                    "state": location.state,
                    "latitude": location.latitude,
                    "longitude": location.longitude,
                    "status": "matched",
                    "error": "",
                },
            )
            return location
    except Exception as exc:
        error = f"Census geocoder failed: {exc}"

    try:
        location = _photon(query)
    except Exception as exc:
        error = f"Photon geocoder failed: {exc}"
    else:
        if location:
            GeocodedLocation.objects.update_or_create(
                query=query,
                defaults={
                    "display_name": location.display_name,
                    "state": location.state,
                    "latitude": location.latitude,
                    "longitude": location.longitude,
                    "status": "matched",
                    "error": "",
                },
            )
            return location

    try:
        location = _nominatim(query)
    except Exception as exc:
        error = f"Geocoder failed: {exc}"
    else:
        if location:
            GeocodedLocation.objects.update_or_create(
                query=query,
                defaults={
                    "display_name": location.display_name,
                    "state": location.state,
                    "latitude": location.latitude,
                    "longitude": location.longitude,
                    "status": "matched",
                    "error": "",
                },
            )
            return location

    GeocodedLocation.objects.update_or_create(
        query=query,
        defaults={
            "display_name": "", "state": "", "latitude": None, "longitude": None,
            "status": "failed", "error": error[:500],
        },
    )
    raise ValueError(error)
