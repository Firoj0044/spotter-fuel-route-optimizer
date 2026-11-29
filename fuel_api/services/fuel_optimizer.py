"""Cost-optimal fuel stops along an OSRM route.

The route geometry is projected with NumPy (a pure-Python loop over tens of
thousands of OSRM points was too slow). A DAG shortest-path dynamic program
then picks the cheapest legal refuelling sequence under the 500-mile range.

Default planning uses only verified, address-consistent stations. The explicit
``ambiguous`` mode is diagnostic and is never selected by the API default.

Assumptions are deliberately simple and auditable: the vehicle starts empty,
buys exactly the fuel required for the next leg, and ends empty. Tank capacity
is 50 gallons (500 miles at 10 MPG), and a leg never exceeds that range.
"""

import math
from dataclasses import dataclass

import numpy as np

from fuel_api.models import FuelStation
from fuel_api.services.fuel_data import median_price_for_state
from fuel_api.services.geocoding_qc import (
    AMBIGUOUS_QUALITIES,
    VERIFIED_QUALITIES,
    normalize_candidate_mode,
)

MAX_RANGE_MILES = 500.0
MILES_PER_GALLON = 10.0
FUEL_CAPACITY_GALLONS = 50.0
MAX_STATION_DISTANCE_MILES = 5.0
MAX_PROJECTION_POINTS = 1500
EARTH_RADIUS_MILES = 3958.7613
COST_TIE_EPSILON = 1e-9


class NoFeasibleRouteError(Exception):
    """Raised when no verified station chain can cover the route."""


@dataclass
class Candidate:
    """A station projected onto the driving route."""

    station_id: int
    name: str
    address: str
    city: str
    state: str
    latitude: float
    longitude: float
    price_per_gallon: float
    along_miles: float
    off_route_miles: float


def haversine_miles(point_a, point_b) -> float:
    """Great-circle distance in miles between two ``(lat, lon)`` pairs."""
    lat1, lon1 = map(np.radians, point_a)
    lat2, lon2 = map(np.radians, point_b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    value = np.sin(dlat / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2) ** 2
    return float(2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(min(1.0, max(0.0, value)))))


def _haversine_arrays(lat1, lon1, lat2, lon2):
    """Vectorized haversine distance for four arrays of radians."""
    lat1 = np.radians(np.asarray(lat1, dtype=float))
    lon1 = np.radians(np.asarray(lon1, dtype=float))
    lat2 = np.radians(np.asarray(lat2, dtype=float))
    lon2 = np.radians(np.asarray(lon2, dtype=float))
    dlat, dlon = lat2 - lat1, lon2 - lon1
    value = np.sin(dlat / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(np.clip(value, 0.0, 1.0)))


def project_onto_route(point, coordinates) -> tuple[float, float]:
    """Return ``(miles along route, perpendicular miles)`` for a ``(lat, lon)``."""
    points = np.asarray(coordinates, dtype=float)
    if points.shape[0] < 2:
        raise NoFeasibleRouteError("Route geometry has too few points")
    lons, lats = points[:, 0], points[:, 1]
    lon1, lat1, lon2, lat2 = lons[:-1], lats[:-1], lons[1:], lats[1:]
    dlon, dlat = lon2 - lon1, lat2 - lat1
    denominator = dlon * dlon + dlat * dlat
    fraction = np.zeros(denominator.shape, dtype=float)
    valid = denominator > 0
    fraction[valid] = (
        (point[1] - lon1[valid]) * dlon[valid]
        + (point[0] - lat1[valid]) * dlat[valid]
    ) / denominator[valid]
    np.clip(fraction, 0.0, 1.0, out=fraction)

    closest_lat = lat1 + fraction * dlat
    closest_lon = lon1 + fraction * dlon
    off_distances = _haversine_arrays(point[0], point[1], closest_lat, closest_lon)
    index = int(np.argmin(off_distances))
    segment_lengths = _haversine_arrays(lat1, lon1, lat2, lon2)
    along = float(
        segment_lengths[:index].sum() + segment_lengths[index] * fraction[index]
    )
    return along, float(off_distances[index])


def simplify_geometry(coordinates, max_points=MAX_PROJECTION_POINTS):
    """Evenly sample dense OSRM geometry for projection; full data stays in the API."""
    count = len(coordinates)
    if count <= max_points:
        return list(coordinates)
    step = int(np.ceil(count / max_points))
    simplified = [coordinates[index] for index in range(0, count, step)]
    if simplified[-1] != coordinates[-1]:
        simplified.append(coordinates[-1])
    return simplified


def _geometry_miles(coordinates) -> float:
    """Sum the haversine lengths of a GeoJSON lon/lat coordinate list."""
    points = np.asarray(coordinates, dtype=float)
    if points.shape[0] < 2:
        return 0.0
    lengths = _haversine_arrays(
        points[:-1, 1], points[:-1, 0], points[1:, 1], points[1:, 0]
    )
    return float(lengths.sum())


def _project_many(points, coordinates) -> tuple[np.ndarray, np.ndarray]:
    """Project every ``(lat, lon)`` point at once onto one simplified route.

    This is the same math as ``project_onto_route`` but shares the segment
    arrays across all stations. A Chicago -> Houston request has roughly 1400
    projected segments and ~180 corridor stations; batching removes the Python
    loop that previously repeated that work for every station.
    """
    if not points:
        return np.array([]), np.array([])
    segments = np.asarray(coordinates, dtype=float)
    if segments.shape[0] < 2:
        raise NoFeasibleRouteError("Route geometry has too few points")
    station_points = np.asarray(points, dtype=float)
    point_lats = station_points[:, 0][:, None]
    point_lons = station_points[:, 1][:, None]

    lon1, lat1 = segments[:-1, 0], segments[:-1, 1]
    lon2, lat2 = segments[1:, 0], segments[1:, 1]
    dlon, dlat = lon2 - lon1, lat2 - lat1
    denominator = dlon * dlon + dlat * dlat
    fraction = np.zeros((len(points), len(dlon)), dtype=float)
    valid = denominator > 0
    fraction[:, valid] = (
        (point_lons - lon1[valid]) * dlon[valid]
        + (point_lats - lat1[valid]) * dlat[valid]
    ) / denominator[valid]
    np.clip(fraction, 0.0, 1.0, out=fraction)

    closest_lat = lat1 + fraction * dlat
    closest_lon = lon1 + fraction * dlon
    off = _haversine_arrays(point_lats, point_lons, closest_lat, closest_lon)
    indices = np.argmin(off, axis=1)
    rows = np.arange(len(points))
    segment_lengths = _haversine_arrays(lat1, lon1, lat2, lon2)
    prefix = np.concatenate(([0.0], np.cumsum(segment_lengths)))
    along = prefix[indices] + segment_lengths[indices] * fraction[rows, indices]
    return along, off[rows, indices]


def find_candidates(
    coordinates, distance_miles: float | None = None, station_quality: str = "verified"
) -> list[Candidate]:
    """Stations within 5 miles of the route, cheapest rack per OPIS id.

    ``station_quality`` defaults to ``verified``. The explicit ``ambiguous``
    mode is diagnostic only and keeps low-confidence records out of normal
    route planning. Results are ordered by ``(along_miles, station_id)`` so a
    repeated request always produces the identical candidate chain.
    """
    if len(coordinates) < 2:
        raise NoFeasibleRouteError("Route geometry has too few points")
    mode = normalize_candidate_mode(station_quality)
    total_miles = float(distance_miles or _geometry_miles(coordinates))
    if not math.isfinite(total_miles) or total_miles <= 0:
        raise NoFeasibleRouteError("Route distance must be positive and finite")
    simplified = simplify_geometry(coordinates)
    projected_total = _geometry_miles(simplified)
    scale = total_miles / projected_total if projected_total > 0 else 1.0

    lats = [point[1] for point in coordinates]
    lons = [point[0] for point in coordinates]
    mean_lat = float(np.mean(lats))
    lat_pad = MAX_STATION_DISTANCE_MILES / 69.0
    lon_pad = MAX_STATION_DISTANCE_MILES / (
        69.0 * max(0.2, float(np.cos(np.radians(mean_lat))))
    )
    queryset = FuelStation.objects.filter(
        latitude__isnull=False, longitude__isnull=False,
        latitude__gte=min(lats) - lat_pad, latitude__lte=max(lats) + lat_pad,
        longitude__gte=min(lons) - lon_pad, longitude__lte=max(lons) + lon_pad,
    ).order_by("id").only(
        "id", "opis_id", "name", "address", "city", "state",
        "latitude", "longitude", "price_per_gallon",
    )
    if mode == "ambiguous":
        queryset = queryset.filter(
            geocode_status="ambiguous", match_quality__in=AMBIGUOUS_QUALITIES
        )
    else:
        queryset = queryset.filter(
            geocode_status="matched", match_quality__in=VERIFIED_QUALITIES
        )

    stations = list(queryset)
    alongs, offs = _project_many(
        [(station.latitude, station.longitude) for station in stations], simplified
    )
    cheapest_by_opis: dict[int, Candidate] = {}
    for station, along, off in zip(stations, alongs, offs):
        if float(off) > MAX_STATION_DISTANCE_MILES:
            continue
        price = float(station.price_per_gallon)
        existing = cheapest_by_opis.get(station.opis_id)
        if existing and existing.price_per_gallon <= price:
            continue
        cheapest_by_opis[station.opis_id] = Candidate(
            station_id=station.id,
            name=station.name,
            address=station.address,
            city=station.city,
            state=station.state,
            latitude=station.latitude,
            longitude=station.longitude,
            price_per_gallon=price,
            along_miles=float(along) * scale,
            off_route_miles=float(off),
        )
    return sorted(
        cheapest_by_opis.values(),
        key=lambda item: (item.along_miles, item.station_id),
    )


@dataclass
class _Node:
    along: float
    price: float
    candidate: Candidate | None


def optimize_route(start_state, route_distance_miles, candidates) -> dict:
    """Return the globally cheapest legal chain of fuel stops.

    Ties are resolved deterministically: first prefer fewer stops, then the
    predecessor earlier along the route. This avoids arbitrary zero-cost
    intermediate stops surviving because of floating-point noise.
    """
    distance = float(route_distance_miles)
    if not math.isfinite(distance) or distance <= 0:
        raise NoFeasibleRouteError("Route distance must be positive and finite")

    ordered = sorted(candidates, key=lambda item: (item.along_miles, item.station_id))
    nodes = [_Node(0.0, median_price_for_state(start_state), None)]
    for candidate in ordered:
        if not (
            math.isfinite(candidate.along_miles)
            and math.isfinite(candidate.price_per_gallon)
            and candidate.price_per_gallon > 0
        ):
            continue
        if 0 < candidate.along_miles < distance:
            nodes.append(
                _Node(candidate.along_miles, candidate.price_per_gallon, candidate)
            )
    nodes.append(_Node(distance, 0.0, None))

    costs = [float("inf")] * len(nodes)
    previous = [-1] * len(nodes)
    stop_counts = [0] * len(nodes)
    costs[0] = 0.0
    for index in range(1, len(nodes)):
        for prior in range(index):
            leg = nodes[index].along - nodes[prior].along
            if leg > MAX_RANGE_MILES + 1e-9:
                continue
            cost = costs[prior] + leg / MILES_PER_GALLON * nodes[prior].price
            count = stop_counts[prior] + (1 if nodes[index].candidate else 0)
            if cost < costs[index] - COST_TIE_EPSILON:
                costs[index], previous[index], stop_counts[index] = cost, prior, count
            elif abs(cost - costs[index]) <= COST_TIE_EPSILON and (
                count < stop_counts[index]
                or (count == stop_counts[index] and prior < previous[index])
            ):
                costs[index], previous[index], stop_counts[index] = cost, prior, count
    if previous[-1] < 0:
        raise NoFeasibleRouteError(
            "No fuel-stop chain covers this route with a 500-mile range"
        )

    path = []
    index = previous[-1]
    while index > 0:
        path.append(index)
        index = previous[index]
    path.reverse()

    fuel_stops = []
    chain = [0] + path + [len(nodes) - 1]
    for position, node_index in enumerate(path):
        stop = nodes[node_index]
        before = nodes[chain[position]].along
        after = nodes[chain[position + 2]].along
        candidate = stop.candidate
        fuel_stops.append({
            "station_id": candidate.station_id,
            "name": candidate.name,
            "address": candidate.address,
            "city": candidate.city,
            "state": candidate.state,
            "latitude": round(candidate.latitude, 6),
            "longitude": round(candidate.longitude, 6),
            "price_per_gallon": round(candidate.price_per_gallon, 2),
            "off_route_miles": round(candidate.off_route_miles, 2),
            "gallons_required": round((after - stop.along) / MILES_PER_GALLON, 2),
            "miles_from_previous_stop": round(stop.along - before, 1),
            "miles_to_next_stop": round(after - stop.along, 1),
            "cost_usd": round(
                (after - stop.along) / MILES_PER_GALLON * stop.price, 2
            ),
        })

    leg_miles = []
    breakdown = []
    purchased_gallons = 0.0
    for position in range(len(chain) - 1):
        source = nodes[chain[position]]
        target = nodes[chain[position + 1]]
        miles = target.along - source.along
        gallons = miles / MILES_PER_GALLON
        if miles > MAX_RANGE_MILES + 1e-9 or gallons > FUEL_CAPACITY_GALLONS + 1e-9:
            raise NoFeasibleRouteError("A leg exceeds the 500-mile range")
        leg_miles.append(miles)
        purchased_gallons += gallons
        breakdown.append({
            "segment": "departure" if position == 0 else "fuel_stop",
            "station_id": source.candidate.station_id if source.candidate else None,
            "miles": round(miles, 3),
            "gallons": round(gallons, 6),
            "price_per_gallon": round(source.price, 6),
            "cost_usd": round(gallons * source.price, 6),
        })

    # Full-precision leg breakdown. Displayed stop cards are rounded, so this
    # breakdown is what makes the total auditable against the CSV prices.
    consumed_gallons = distance / MILES_PER_GALLON
    ending_gallons = purchased_gallons - consumed_gallons
    if abs(ending_gallons) < 1e-9:
        ending_gallons = 0.0
    return {
        "fuel_stops": fuel_stops,
        "cost_breakdown": breakdown,
        "total_gallons": round(consumed_gallons, 2),
        "total_fuel_cost": round(costs[-1], 2),
        "max_leg_miles": round(max(leg_miles), 3),
        # Explicit fuel accounting: the model starts empty and ends empty, so
        # purchased and consumed are equal. Kept separate so the assumption is
        # never silently conflated with a full-tank start.
        "initial_fuel_gallons": 0.0,
        "ending_fuel_gallons": round(ending_gallons, 6),
        "total_fuel_consumed_gallons": round(consumed_gallons, 6),
        "total_fuel_purchased_gallons": round(purchased_gallons, 6),
    }
