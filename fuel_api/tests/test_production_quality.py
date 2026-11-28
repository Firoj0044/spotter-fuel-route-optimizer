"""Regression and edge-case tests for the production-quality upgrade."""

import tempfile
import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests
from django.test import TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient

from fuel_api.models import FuelStation, GeocodedLocation, RouteCache, StateFuelPrice
from fuel_api.services.fuel_data import import_fuel_csv
from fuel_api.services.fuel_optimizer import (
    Candidate,
    NoFeasibleRouteError,
    find_candidates,
    optimize_route,
)
from fuel_api.services.geocoding import Location, geocode_stations
from fuel_api.services.routing import get_route

PAYLOAD = {"start_location": "Chicago, IL, USA", "destination": "Houston, TX, USA"}
ROUTE_PAYLOAD = {
    "code": "Ok",
    "routes": [{
        "distance": 1609344.0,
        "duration": 36000.0,
        "geometry": {"type": "LineString", "coordinates": [[-87.62, 41.88], [-95.37, 29.76]]},
    }],
}


def candidate(station_id, along, price):
    return Candidate(
        station_id=station_id, name=f"Stop {station_id}", address="EXIT 1",
        city="Town", state="IL", latitude=40.0, longitude=-89.0,
        price_per_gallon=price, along_miles=along, off_route_miles=2.0,
    )


class ApiEdgeCaseTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        StateFuelPrice.objects.create(state="IL", median_price=3.0, sample_count=1)
        StateFuelPrice.objects.create(state="US", median_price=3.0, sample_count=1)

    def test_same_origin_and_destination_is_rejected(self):
        response = self.client.post(
            "/api/route/",
            {"start_location": "Chicago, IL", "destination": "chicago, il"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("must differ", str(response.json()["details"]))

    def test_control_characters_are_rejected(self):
        response = self.client.post(
            "/api/route/",
            {"start_location": "Chicago,\nIL", "destination": "Houston, TX"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_malformed_json_is_a_client_error(self):
        response = self.client.post(
            "/api/route/", "{not json", content_type="application/json"
        )
        self.assertEqual(response.status_code, 400)

    def test_invalid_quality_reports_field_details(self):
        response = self.client.post(
            "/api/route/", dict(PAYLOAD, station_quality="all"), format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("station_quality", str(response.json()["details"]))

    @patch("fuel_api.views.get_route", side_effect=requests.Timeout("routing timeout"))
    @patch(
        "fuel_api.views.geocode_location",
        side_effect=[
            Location("Chicago, IL, USA", "Chicago", "IL", 41.88, -87.62),
            Location("Houston, TX, USA", "Houston", "TX", 29.76, -95.37),
        ],
    )
    def test_routing_timeout_returns_bad_gateway(self, _geocode, _route):
        response = self.client.post("/api/route/", PAYLOAD, format="json")
        self.assertEqual(response.status_code, 502)

    @override_settings(DEBUG=False)
    @patch("config.exception_handler.logger.exception")
    @patch("fuel_api.views.geocode_location", side_effect=RuntimeError("secret trace"))
    def test_unhandled_error_is_generic(self, _geocode, _log):
        response = self.client.post("/api/route/", PAYLOAD, format="json")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"], "Internal server error")
        self.assertNotIn("secret", response.content.decode())


class OptimizerEdgeCaseTests(TestCase):
    def setUp(self):
        StateFuelPrice.objects.create(state="IL", median_price=3.0, sample_count=1)
        StateFuelPrice.objects.create(state="US", median_price=3.0, sample_count=1)

    def test_equal_price_ties_are_deterministic_and_use_fewer_stops(self):
        stops = [candidate(1, 200.0, 2.5), candidate(2, 200.0, 2.5),
                 candidate(3, 600.0, 2.0)]
        forward = optimize_route("IL", 1000.0, stops)
        reverse = optimize_route("IL", 1000.0, list(reversed(stops)))
        self.assertEqual(
            [item["station_id"] for item in forward["fuel_stops"]],
            [1, 3],
        )
        self.assertEqual(forward["fuel_stops"], reverse["fuel_stops"])
        self.assertEqual(forward["total_fuel_cost"], reverse["total_fuel_cost"])

    def test_fuel_arithmetic_is_explicit(self):
        plan = optimize_route(
            "IL", 1079.513081, [candidate(1, 400.0, 3.0), candidate(2, 800.0, 3.0)]
        )
        accounting = plan
        self.assertAlmostEqual(accounting["total_fuel_consumed_gallons"], 107.951308, places=6)
        self.assertAlmostEqual(accounting["total_fuel_purchased_gallons"], 107.951308, places=6)
        self.assertEqual(accounting["initial_fuel_gallons"], 0.0)
        self.assertEqual(accounting["ending_fuel_gallons"], 0.0)
        self.assertAlmostEqual(
            sum(item["gallons"] for item in plan["cost_breakdown"]),
            107.951308, places=5,
        )
        self.assertLessEqual(plan["max_leg_miles"], 500.0)

    def test_no_feasible_route_with_gap_longer_than_range(self):
        with self.assertRaises(NoFeasibleRouteError):
            optimize_route("IL", 1200.0, [candidate(1, 100.0, 2.0)])

    def test_candidate_finder_ignores_missing_coordinates_and_duplicate_racks(self):
        geometry = [[-90.0, 40.0], [-89.0, 40.0]]
        common = dict(
            opis_id=7, name="Rack", address="EXIT 1", city="Town", state="IL",
            geocode_status="matched", match_quality="exact",
        )
        FuelStation.objects.create(
            **common, rack_id="A", price_per_gallon=3.0,
            latitude=40.0, longitude=-89.9,
        )
        FuelStation.objects.create(
            **common, rack_id="B", price_per_gallon=2.5,
            latitude=40.0, longitude=-89.9,
        )
        FuelStation.objects.create(
            **dict(common, opis_id=8), rack_id="C", price_per_gallon=1.0,
            latitude=None, longitude=None,
        )
        results = find_candidates(geometry, distance_miles=69.0)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].price_per_gallon, 2.5)


class GeocodingPipelineTests(TestCase):
    def test_batch_import_records_provider_quality_attempts_and_timestamp(self):
        station = FuelStation.objects.create(
            opis_id=1, name="Stop", address="MAIN ST", city="Springfield",
            state="IL", rack_id="1", price_per_gallon=3.0,
        )
        response = MagicMock()
        response.text = (
            f'"{station.id}","MAIN ST, SPRINGFIELD, IL","Match","Exact",'
            '"MAIN ST, SPRINGFIELD, IL, 62701","-89.6,39.8","",""\n'
        )
        with patch("fuel_api.services.geocoding.requests.post", return_value=response):
            geocode_stations()
        station.refresh_from_db()
        self.assertEqual(station.geocode_provider, "US Census Batch")
        self.assertEqual(station.match_quality, "exact")
        self.assertEqual(station.geocode_attempts, 1)
        self.assertIsNotNone(station.geocoded_at)

    def test_city_mismatch_from_batch_is_not_verified(self):
        station = FuelStation.objects.create(
            opis_id=2, name="Stop", address="MAIN ST", city="Nashville",
            state="IL", price_per_gallon=3.0,
        )
        response = MagicMock()
        response.text = (
            f'"{station.id}","MAIN ST, NASHVILLE, IL","Match","Exact",'
            '"MAIN ST, HERRIN, IL, 62948","-89.0,37.0","",""\n'
        )
        with patch("fuel_api.services.geocoding.requests.post", return_value=response):
            geocode_stations()
        station.refresh_from_db()
        self.assertEqual(station.geocode_status, "ambiguous")
        self.assertEqual(station.match_quality, "city_mismatch")


class CsvReimportTests(TestCase):
    def test_reimport_preserves_geocoding_for_identical_rows(self):
        header = "OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price\n"
        row = "1,STOP A,EXIT 1,Alpha,IL,10,3.00\n"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fuel.csv"
            path.write_text(header + row, encoding="utf-8")
            import_fuel_csv(path)
            station = FuelStation.objects.get()
            station.latitude, station.longitude = 40.0, -89.0
            station.geocode_status, station.match_quality = "matched", "exact"
            station.geocode_provider = "US Census Batch"
            station.save()
            import_fuel_csv(path)
            station.refresh_from_db()
            self.assertEqual(FuelStation.objects.count(), 1)
            self.assertEqual((station.latitude, station.longitude), (40.0, -89.0))
            self.assertEqual(station.match_quality, "exact")


class RoutingValidationTests(TestCase):
    def test_malformed_route_payload_is_rejected(self):
        response = MagicMock()
        response.json.return_value = {
            "code": "Ok",
            "routes": [{"distance": 100.0, "duration": 60.0,
                        "geometry": {"coordinates": [[0.0, 0.0]]}}],
        }
        with patch("fuel_api.services.routing.requests.get", return_value=response):
            with self.assertRaises(ValueError):
                get_route(41.0, -87.0, 29.0, -95.0)
        self.assertEqual(RouteCache.objects.count(), 0)


class ConcurrentRouteTests(TransactionTestCase):
    def test_concurrent_requests_do_not_duplicate_cache(self):
        StateFuelPrice.objects.bulk_create([
            StateFuelPrice(state="IL", median_price=3.0, sample_count=1),
            StateFuelPrice(state="US", median_price=3.0, sample_count=1),
        ])
        GeocodedLocation.objects.bulk_create([
            GeocodedLocation(query=PAYLOAD["start_location"], display_name="Chicago",
                             state="IL", latitude=41.88, longitude=-87.62,
                             status="matched"),
            GeocodedLocation(query=PAYLOAD["destination"], display_name="Houston",
                             state="TX", latitude=29.76, longitude=-95.37,
                             status="matched"),
        ])
        calls = []
        barrier = threading.Barrier(4)
        results = []
        errors = []

        def fake_get(*_args, **_kwargs):
            calls.append(1)
            response = MagicMock()
            response.json.return_value = ROUTE_PAYLOAD
            return response

        def worker():
            try:
                barrier.wait(timeout=15)
                response = APIClient().post("/api/route/", PAYLOAD, format="json")
                results.append(response.status_code)
            except Exception as exc:  # recorded and asserted after joining
                errors.append(repr(exc))

        with patch(
            "fuel_api.views.find_candidates",
            return_value=[candidate(1, 400.0, 3.0), candidate(2, 800.0, 3.0)],
        ), patch("fuel_api.services.routing.requests.get", side_effect=fake_get):
            threads = [threading.Thread(target=worker) for _ in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=30)

            self.assertEqual(errors, [])
            self.assertEqual(sorted(results), [200, 200, 200, 200])
            self.assertEqual(RouteCache.objects.count(), 1)
            self.assertLessEqual(len(calls), 4)
            before = len(calls)
            response = APIClient().post("/api/route/", PAYLOAD, format="json")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(calls), before)
