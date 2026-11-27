"""Cost-optimal fuel stops along an OSRM route.

The route geometry is projected onto with NumPy (a pure Python loop over tens
of thousands of OSRM points was too slow), then a DAG shortest-path dynamic
program picks the cheapest sequence of refuels under the 500-mile range.
"""

from dataclasses import dataclass

import numpy as np
from django.db.models import Q

from fuel_api.models import FuelStation
from fuel_api.services.fuel_data import median_price_for_state

MAX_RANGE_MILES = 500.0
MILES_PER_GALLON = 10.0
FUEL_CAPACITY_GALLONS = 50.0
MAX_STATION_DISTANCE_MILES = 25.0
MAX_PROJECTION_POINTS = 1500
EARTH_RADIUS_MILES = 3958.7613


class NoFeasibleRouteError(Exception):
    pass


@dataclass
class Candidate:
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
    lat1, lon1 = map(np.radians, point_a)
    lat2, lon2 = map(np.radians, point_b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    value = np.sin(dlat / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2) ** 2
    return float(2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(min(1.0, max(0.0, value)))))


def _haversine_arrays(lat1, lon1, lat2, lon2):
    lat1 = np.radians(np.asarray(lat1, dtype=float))
    lon1 = np.radians(np.asarray(lon1, dtype=float))
    lat2 = np.radians(np.asarray(lat2, dtype=float))
    lon2 = np.radians(np.asarray(lon2, dtype=float))
    dlat, dlon = lat2 - lat1, lon2 - lon1
    value = np.sin(dlat / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(np.clip(value, 0.0, 1.0)))


def project_onto_route(point, coordinates) -> tuple:
    """Return (miles along route, perpendicular miles) for a (lat, lon)."""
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
    """Evenly sample dense OSRM geometry for projection. Full data stays in the API."""
    count = len(coordinates)
    if count <= max_points:
        return list(coordinates)
    step = int(np.ceil(count / max_points))
    simplified = [coordinates[index] for index in range(0, count, step)]
    if simplified[-1] != coordinates[-1]:
        simplified.append(coordinates[-1])
    return simplified


def _geometry_miles(coordinates) -> float:
    points = np.asarray(coordinates, dtype=float)
    if points.shape[0] < 2:
        return 0.0
    lengths = _haversine_arrays(
        points[:-1, 1], points[:-1, 0], points[1:, 1], points[1:, 0]
    )
    return float(lengths.sum())


def find_candidates(coordinates, distance_miles=None) -> list:
    """Stations within 25 miles of the route, cheapest rack per OPIS id."""
    if len(coordinates) < 2:
        raise NoFeasibleRouteError("Route geometry has too few points")
    total_miles = float(distance_miles or _geometry_miles(coordinates))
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
    ).filter(Q(geocode_status="matched"))

    cheapest_by_opis = {}
    for station in queryset:
        along, off = project_onto_route(
            (station.latitude, station.longitude), simplified
        )
        if off > MAX_STATION_DISTANCE_MILES:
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
            along_miles=along * scale,
            off_route_miles=off,
        )
    return sorted(cheapest_by_opis.values(), key=lambda item: item.along_miles)


@dataclass
class _Node:
    along: float
    price: float
    candidate: Candidate | None


def optimize_route(start_state, route_distance_miles, candidates) -> dict:
    """Cheapest refuelling chain; every leg is at most 500 miles."""
    distance = float(route_distance_miles)
    if distance <= 0:
        raise NoFeasibleRouteError("Route distance is zero")
    nodes = [_Node(0.0, median_price_for_state(start_state), None)]
    nodes.extend(
        _Node(candidate.along_miles, candidate.price_per_gallon, candidate)
        for candidate in candidates
        if 0 < candidate.along_miles < distance
    )
    nodes.append(_Node(distance, 0.0, None))

    costs = [float("inf")] * len(nodes)
    previous = [-1] * len(nodes)
    costs[0] = 0.0
    for index in range(1, len(nodes)):
        for prior in range(index):
            leg = nodes[index].along - nodes[prior].along
            if leg > MAX_RANGE_MILES + 1e-9:
                continue
            cost = costs[prior] + leg / MILES_PER_GALLON * nodes[prior].price
            if cost < costs[index]:
                costs[index] = cost
                previous[index] = prior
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
            "gallons_required": round((after - stop.along) / MILES_PER_GALLON, 2),
            "miles_from_previous_stop": round(stop.along - before, 1),
            "miles_to_next_stop": round(after - stop.along, 1),
            "cost_usd": round(
                (after - stop.along) / MILES_PER_GALLON * stop.price, 2
            ),
        })

    for stop in fuel_stops:
        if stop["miles_from_previous_stop"] > MAX_RANGE_MILES:
            raise NoFeasibleRouteError("A leg exceeds the 500-mile range")
    if distance - nodes[path[-1] if path else 0].along > MAX_RANGE_MILES:
        raise NoFeasibleRouteError("Final leg exceeds the 500-mile range")

    # Full-precision leg breakdown. Displayed stop cards are rounded, so this
    # breakdown is what makes the total auditable against the CSV prices.
    breakdown = []
    purchased_gallons = 0.0
    for position in range(len(chain) - 1):
        source = nodes[chain[position]]
        target = nodes[chain[position + 1]]
        leg_miles = target.along - source.along
        gallons = leg_miles / MILES_PER_GALLON
        purchased_gallons += gallons
        breakdown.append({
            "segment": "departure" if position == 0 else "fuel_stop",
            "station_id": source.candidate.station_id if source.candidate else None,
            "miles": round(leg_miles, 3),
            "gallons": round(gallons, 6),
            "price_per_gallon": round(source.price, 6),
            "cost_usd": round(gallons * source.price, 6),
        })

    consumed_gallons = distance / MILES_PER_GALLON
    return {
        "fuel_stops": fuel_stops,
        "cost_breakdown": breakdown,
        "total_gallons": round(consumed_gallons, 2),
        "total_fuel_cost": round(costs[-1], 2),
        "max_leg_miles": MAX_RANGE_MILES,
        # Explicit fuel accounting: the model starts empty and ends empty, so
        # purchased and consumed are equal. Kept separate so the assumption is
        # never silently conflated with a full-tank start.
        "initial_fuel_gallons": 0.0,
        "ending_fuel_gallons": round(purchased_gallons - consumed_gallons, 6),
        "total_fuel_consumed_gallons": round(consumed_gallons, 6),
        "total_fuel_purchased_gallons": round(purchased_gallons, 6),
    }
