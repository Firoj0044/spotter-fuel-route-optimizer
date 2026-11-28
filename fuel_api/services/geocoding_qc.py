"""Validation and matching helpers for the bulk station-geocoding pipeline."""

import re

QUALITY_RANK = {
    "poi_exact": 6,
    "exact": 5,
    "poi_fuzzy": 4,
    "non_exact": 3,
    "ambiguous": 2,
}

# Default route planning is deliberately restricted to records that were both
# positively matched and checked for address/city consistency. Census Exact and
# OSM POI matches qualify; POI fuzzy matches qualify only because the pipeline
# accepted them with city evidence and no equally scored name tie.
VERIFIED_QUALITIES = frozenset({"exact", "poi_exact", "poi_fuzzy"})

# All remaining geocoded records stay in the database for inspection. They are
# never used by the default optimizer; city_mismatch is a subset of this group.
AMBIGUOUS_QUALITIES = frozenset({"ambiguous", "non_exact", "city_mismatch"})

CANDIDATE_MODES = ("verified", "ambiguous")
DEFAULT_CANDIDATE_MODE = "verified"


def normalize_name(value: str) -> str:
    """Normalize a station/POI name for matching (#numbers and punctuation removed)."""
    text = re.sub(r"#\s*\d+[A-Za-z]?", " ", str(value or "").upper())
    text = re.sub(r"[^A-Z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def valid_coordinates_for_state(state: str, latitude: float, longitude: float) -> bool:
    """Reject out-of-range or obviously non-USA coordinates for the row's state."""
    try:
        lat, lon = float(latitude), float(longitude)
    except (TypeError, ValueError):
        return False
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return False
    code = str(state or "").strip().upper()[:2]
    if code == "AK":
        return 51 <= lat <= 72 and -180 <= lon <= -129
    if code == "HI":
        return 18 <= lat <= 23 and -161 <= lon <= -154
    return 24 <= lat <= 50 and -125 <= lon <= -66


def city_matches(osm_city: str, csv_city: str) -> bool | None:
    """True/False when comparable, None when the provider omitted usable city evidence.

    A one- or two-character provider value (for example OSM ``addr:city="i"``)
    is not evidence: substring matching would accept it for almost any city.
    """
    if not osm_city:
        return None
    a, b = normalize_name(osm_city), normalize_name(csv_city)
    if len(a) < 3 or len(b) < 3:
        return None
    return a == b or a in b or b in a


def poi_name_score(station_name: str, poi_name: str) -> tuple:
    """Return (score, quality) for a station-name vs OSM-POI-name match."""
    left, right = normalize_name(station_name), normalize_name(poi_name)
    if len(left) < 4 or len(right) < 4:
        return 0, ""
    if left == right:
        return 10, "poi_exact"
    if len(left) >= 6 and len(right) >= 6 and (left in right or right in left):
        return 7, "poi_fuzzy"
    return 0, ""


def matched_city_consistent(matched_address: str, city: str, state: str) -> bool | None:
    """Check a Census matched address against the CSV city/state.

    Returns True/False when the provider supplied a parseable city and state,
    or None when there is nothing comparable.
    """
    text = str(matched_address or "")
    match = re.search(r",\s*([^,]+),\s*([A-Z]{2})\b", text)
    if not match:
        return None
    matched_state = match.group(2).strip().upper()
    if matched_state != str(state or "").strip().upper()[:2]:
        return False
    result = city_matches(match.group(1), city)
    return None if result is None else result


def normalize_candidate_mode(mode: str) -> str:
    """Validate the optional station-quality setting used by the API."""
    value = str(mode or DEFAULT_CANDIDATE_MODE).strip().lower()
    if value not in CANDIDATE_MODES:
        raise ValueError(
            "station_quality must be one of: " + ", ".join(CANDIDATE_MODES)
        )
    return value


def is_verified_station(status: str, match_quality: str) -> bool:
    """True only for positively matched, address-consistent station records."""
    return (
        str(status or "").strip().lower() == "matched"
        and str(match_quality or "").strip().lower() in VERIFIED_QUALITIES
    )


def is_ambiguous_station(status: str, match_quality: str) -> bool:
    """True for low-confidence records kept only for diagnostic inspection."""
    return (
        str(status or "").strip().lower() == "ambiguous"
        and str(match_quality or "").strip().lower() in AMBIGUOUS_QUALITIES
    )


def _provider_city_state(matched_address: str) -> tuple[str | None, str | None]:
    """Extract city/state from Census or OSM ``matched_address`` text."""
    match = re.search(r",\s*([^,]+),\s*([A-Z]{2})\b", str(matched_address or ""))
    if not match:
        return None, None
    return match.group(1).strip(), match.group(2).strip().upper()


def verified_address_consistent(
    status: str,
    match_quality: str,
    matched_address: str,
    city: str,
    state: str,
) -> bool:
    """True only when the saved match has positive city/state evidence.

    Used to audit existing rows after a provider change and to guard against
    short tokens such as OSM ``addr:city="i"`` being counted as a city match.
    """
    if not is_verified_station(status, match_quality):
        return False
    provider_city, provider_state = _provider_city_state(matched_address)
    if provider_city is None:
        return False
    if provider_state and provider_state != str(state or "").strip().upper()[:2]:
        return False
    return city_matches(provider_city, city) is True


def usable_status(status: str, mode: str = DEFAULT_CANDIDATE_MODE) -> bool:
    """Backward-compatible status gate; default is verified-only.

    Callers that need match-quality checks should use ``is_verified_station``
    or ``is_ambiguous_station`` instead.
    """
    value = normalize_candidate_mode(mode)
    if value == "ambiguous":
        return str(status or "").strip().lower() == "ambiguous"
    return str(status or "").strip().lower() == "matched"
