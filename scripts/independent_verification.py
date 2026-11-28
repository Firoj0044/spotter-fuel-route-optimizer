"""Independent verification of the saved Chicago -> Houston API response.

This script deliberately does not import ``find_candidates`` or
``optimize_route``. It re-implements projection and the dynamic program with
plain Python, uses the full verified station pool, checks every chosen station
against the original CSV, and writes ``docs/independent_verification_verified_only.json``.
"""

import csv
import hashlib
import json
import math
import os
import sys
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from fuel_api.models import FuelStation, GeocodedLocation, RouteCache, StateFuelPrice  # noqa: E402
from fuel_api.services.geocoding_qc import verified_address_consistent, valid_coordinates_for_state  # noqa: E402

settings.ALLOWED_HOSTS = ["testserver", "127.0.0.1", "localhost"]

EARTH_RADIUS = 3958.7613
MAX_RANGE = 500.0
MPG = 10.0
CORRIDOR = 25.0
EPSILON = 1e-9
ORIGIN = "Chicago, IL, USA"
DESTINATION = "Houston, TX, USA"


def haversine(a, b) -> float:
    """Great-circle miles between ``(lat, lon)`` pairs."""
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    value = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    )
    return 2 * EARTH_RADIUS * math.asin(math.sqrt(min(1.0, max(0.0, value))))


def simplify(points, cap=1500):
    """Evenly sample dense geometry, keeping both endpoints."""
    if len(points) <= cap:
        return list(points)
    step = math.ceil(len(points) / cap)
    result = [points[index] for index in range(0, len(points), step)]
    if result[-1] != points[-1]:
        result.append(points[-1])
    return result


def project(point, geometry):
    """Return ``(along_miles, off_route_miles)`` using plain Python."""
    best_off, best_along, cumulative = float("inf"), 0.0, 0.0
    for index in range(len(geometry) - 1):
        lon1, lat1 = geometry[index]
        lon2, lat2 = geometry[index + 1]
        segment = haversine((lat1, lon1), (lat2, lon2))
        dlon, dlat = lon2 - lon1, lat2 - lat1
        denominator = dlon * dlon + dlat * dlat
        if denominator == 0:
            fraction = 0.0
        else:
            fraction = (
                (point[1] - lon1) * dlon + (point[0] - lat1) * dlat
            ) / denominator
            fraction = min(1.0, max(0.0, fraction))
        off = haversine(point, (lat1 + fraction * dlat, lon1 + fraction * dlon))
        if off < best_off:
            best_off, best_along = off, cumulative + segment * fraction
        cumulative += segment
    return best_along, best_off


def main() -> None:
    """Run the independent check and write the JSON evidence file."""
    with (BASE / "docs" / "api_response_verified_only.json").open(
        encoding="utf-8"
    ) as handle:
        api = json.load(handle)

    start = GeocodedLocation.objects.get(query=ORIGIN)
    destination = GeocodedLocation.objects.get(query=DESTINATION)
    raw = f"{start.latitude:.5f},{start.longitude:.5f};{destination.latitude:.5f},{destination.longitude:.5f}"
    key = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    cached = RouteCache.objects.get(cache_key=key)
    distance = float(cached.distance_miles)
    geometry = simplify(cached.geometry)

    projected_miles = sum(
        haversine(
            (geometry[i][1], geometry[i][0]),
            (geometry[i + 1][1], geometry[i + 1][0]),
        )
        for i in range(len(geometry) - 1)
    )
    scale = distance / projected_miles if projected_miles else 1.0

    pool = []
    fields = (
        "id", "opis_id", "name", "address", "city", "state", "latitude",
        "longitude", "price_per_gallon", "geocode_status", "match_quality",
        "matched_address",
    )
    for row in FuelStation.objects.values(*fields):
        if not verified_address_consistent(
            row["geocode_status"], row["match_quality"],
            row["matched_address"], row["city"], row["state"],
        ):
            continue
        if not valid_coordinates_for_state(row["state"], row["latitude"], row["longitude"]):
            continue
        pool.append(row)

    lats = [point[1] for point in cached.geometry]
    lons = [point[0] for point in cached.geometry]
    mean_lat = sum(lats) / len(lats)
    lat_pad = CORRIDOR / 69.0
    lon_pad = CORRIDOR / (69.0 * max(0.2, math.cos(math.radians(mean_lat))))
    in_box = [
        row for row in pool
        if min(lats) - lat_pad <= row["latitude"] <= max(lats) + lat_pad
        and min(lons) - lon_pad <= row["longitude"] <= max(lons) + lon_pad
    ]

    best_by_opis = {}
    for row in in_box:
        along, off = project((row["latitude"], row["longitude"]), geometry)
        if off > CORRIDOR:
            continue
        existing = best_by_opis.get(row["opis_id"])
        if existing is None or float(row["price_per_gallon"]) < float(
            existing["price_per_gallon"]
        ):
            item = dict(row)
            item["along"] = along * scale
            item["off"] = off
            best_by_opis[row["opis_id"]] = item
    candidates = sorted(
        best_by_opis.values(), key=lambda item: (item["along"], item["id"])
    )

    median = (
        StateFuelPrice.objects.filter(state=start.state).first()
        or StateFuelPrice.objects.filter(state="US").first()
    )
    origin_price = float(median.median_price)
    nodes = [{"along": 0.0, "price": origin_price, "station": None}]
    nodes.extend(
        {"along": item["along"], "price": float(item["price_per_gallon"]), "station": item}
        for item in candidates
        if 0 < item["along"] < distance
    )
    nodes.append({"along": distance, "price": 0.0, "station": None})

    costs = [float("inf")] * len(nodes)
    previous = [-1] * len(nodes)
    counts = [0] * len(nodes)
    ways = [0] * len(nodes)
    costs[0], ways[0] = 0.0, 1
    for index in range(1, len(nodes)):
        for prior in range(index):
            leg = nodes[index]["along"] - nodes[prior]["along"]
            if leg > MAX_RANGE + EPSILON:
                continue
            ways[index] += ways[prior]
            cost = costs[prior] + leg / MPG * nodes[prior]["price"]
            count = counts[prior] + (1 if nodes[index]["station"] else 0)
            if cost < costs[index] - EPSILON or (
                abs(cost - costs[index]) <= EPSILON
                and (count < counts[index] or (count == counts[index] and prior < previous[index]))
            ):
                costs[index], previous[index], counts[index] = cost, prior, count

    path = []
    index = previous[-1]
    while index > 0:
        path.append(index)
        index = previous[index]
    path.reverse()
    chain = [0] + path + [len(nodes) - 1]
    legs = []
    for position in range(len(chain) - 1):
        source, target = nodes[chain[position]], nodes[chain[position + 1]]
        miles = target["along"] - source["along"]
        legs.append({
            "from_station_id": source["station"]["id"] if source["station"] else None,
            "to_station_id": target["station"]["id"] if target["station"] else None,
            "miles": round(miles, 6),
            "gallons": round(miles / MPG, 6),
            "price": source["price"],
            "cost": round(miles / MPG * source["price"], 6),
        })

    api_ids = [stop["station_id"] for stop in api["fuel_stops"]]
    by_id = {item["id"]: item for item in candidates}

    def chain_cost(ids):
        sequence = [{"along": 0.0, "price": origin_price}]
        sequence.extend(
            {"along": by_id[station_id]["along"], "price": float(by_id[station_id]["price_per_gallon"])}
            for station_id in ids
        )
        sequence.append({"along": distance, "price": 0.0})
        return sum(
            (sequence[i + 1]["along"] - sequence[i]["along"]) / MPG * sequence[i]["price"]
            for i in range(len(sequence) - 1)
        )

    api_chain_cost = chain_cost(api_ids)

    # Check every chosen station against the untouched original CSV.
    csv_rows = Counter()
    with (BASE / "data" / "fuel-prices-for-be-assessment.csv").open(
        encoding="utf-8-sig", newline=""
    ) as handle:
        for row in csv.DictReader(handle):
            try:
                price = round(float(row["Retail Price"]), 6)
                opis_id = int(float(row["OPIS Truckstop ID"]))
            except (TypeError, ValueError):
                continue
            csv_rows[(
                opis_id, row["Truckstop Name"].strip(), row["Address"].strip(),
                row["City"].strip(), row["State"].strip().upper(), price,
            )] += 1

    csv_checks = []
    for station_id in api_ids:
        station = FuelStation.objects.get(id=station_id)
        key = (
            station.opis_id, station.name, station.address, station.city,
            station.state, round(float(station.price_per_gallon), 6),
        )
        csv_checks.append({
            "station_id": station_id,
            "opis_id": station.opis_id,
            "name": station.name,
            "csv_match": csv_rows[key] > 0,
            "price": round(float(station.price_per_gallon), 6),
        })

    result = {
        "route_distance_miles": distance,
        "geometry_points": len(cached.geometry),
        "projection_points": len(geometry),
        "projection_scale": scale,
        "verified_station_pool": len(pool),
        "candidate_pool_in_bbox": len(in_box),
        "candidate_count_full_verified_set": len(candidates),
        "feasible_chains_to_destination": ways[-1],
        "independent_min_cost": costs[-1],
        "api_chain_cost_recomputed": api_chain_cost,
        "api_total_cost": api["total_fuel_cost"],
        "independent_chosen_station_ids": [
            nodes[index]["station"]["id"] for index in path
        ],
        "api_chosen_station_ids": api_ids,
        "independent_legs": legs,
        "max_segment_miles": max(leg["miles"] for leg in legs),
        "consumed_gallons": distance / MPG,
        "purchased_gallons": sum(leg["gallons"] for leg in legs),
        "ending_gallons": sum(leg["gallons"] for leg in legs) - distance / MPG,
        "csv_station_checks": csv_checks,
        "api_cost_breakdown_sum": sum(
            leg["cost_usd"] for leg in api["cost_breakdown"]
        ),
    }
    with (BASE / "docs" / "independent_verification_verified_only.json").open(
        "w", encoding="utf-8"
    ) as handle:
        json.dump(result, handle, indent=2)

    assert abs(result["independent_min_cost"] - api["total_fuel_cost"]) < 0.005
    assert abs(api_chain_cost - result["independent_min_cost"]) < 1e-6
    assert all(check["csv_match"] for check in csv_checks)
    assert result["max_segment_miles"] <= MAX_RANGE
    assert abs(sum(leg["miles"] for leg in legs) - distance) < 0.001
    assert abs(result["purchased_gallons"] - result["consumed_gallons"]) < 1e-5
    print("VERIFIED: global optimum, CSV records and all legs independently checked")
    print(json.dumps({
        "candidates": len(candidates),
        "feasible_chains": ways[-1],
        "min_cost": costs[-1],
        "api_cost": api["total_fuel_cost"],
        "stops": api_ids,
        "max_leg": result["max_segment_miles"],
    }, indent=2))


if __name__ == "__main__":
    main()
