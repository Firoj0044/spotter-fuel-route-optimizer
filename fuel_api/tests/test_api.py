from unittest.mock import MagicMock, patch

import requests
from django.test import TestCase
from rest_framework.test import APIClient

from fuel_api.models import StateFuelPrice
from fuel_api.services.fuel_optimizer import Candidate
from fuel_api.services.geocoding import Location
from fuel_api.services.routing import RouteResult

PAYLOAD = {
    "start_location": "Chicago, IL, USA",
    "destination": "Houston, TX, USA",
}


def start_location():
    return Location("Chicago, IL, USA", "Chicago, Illinois, USA", "IL", 41.88, -87.62)


def end_location():
    return Location("Houston, TX, USA", "Houston, Texas, USA", "TX", 29.76, -95.37)


def route():
    return RouteResult(
        1000.0, 900.0, [[-87.62, 41.88], [-95.37, 29.76]], "cache:osrm"
    )


def candidates():
    return [
        Candidate(1, "STOP A", "EXIT 1", "Town", "IL", 40.0, -89.0, 2.5, 200.0, 2.0),
        Candidate(2, "STOP B", "EXIT 2", "Town", "TX", 32.0, -94.0, 2.0, 600.0, 3.0),
    ]


class RouteApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        StateFuelPrice.objects.create(state="IL", median_price=3.0, sample_count=1)
        StateFuelPrice.objects.create(state="US", median_price=3.0, sample_count=1)

    @patch("fuel_api.views.find_candidates", return_value=candidates())
    @patch("fuel_api.views.get_route", return_value=route())
    @patch("fuel_api.views.geocode_location", side_effect=[start_location(), end_location()])
    def test_route_success(self, _geocode, _route, _candidates):
        response = self.client.post("/api/route/", PAYLOAD, format="json")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["route"]["distance_miles"], 1000.0)
        self.assertEqual(data["route"]["provider"], "cache:osrm")
        self.assertEqual(len(data["route"]["geometry"]["coordinates"]), 2)
        self.assertEqual(data["vehicle"]["max_range_miles"], 500)
        self.assertEqual(len(data["fuel_stops"]), 2)
        self.assertEqual(data["total_gallons"], 100.0)
        self.assertEqual(data["total_fuel_cost"], 240.0)
        self.assertEqual(data["currency"], "USD")
        self.assertEqual(data["fuel_stops"][0]["price_per_gallon"], 2.5)
        self.assertEqual(data["fuel_stops"][0]["gallons_required"], 40.0)
        self.assertTrue(data["assumptions"])

    def test_missing_fields(self):
        response = self.client.post("/api/route/", {"start_location": "X"}, format="json")
        self.assertEqual(response.status_code, 400)

    @patch("fuel_api.views.geocode_location", side_effect=ValueError("Not in USA"))
    def test_non_usa_location(self, _geocode):
        response = self.client.post("/api/route/", PAYLOAD, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "Not in USA")

    @patch("fuel_api.views.find_candidates", return_value=[])
    @patch("fuel_api.views.get_route", return_value=route())
    @patch("fuel_api.views.geocode_location", side_effect=[start_location(), end_location()])
    def test_no_feasible_chain(self, _geocode, _route, _candidates):
        response = self.client.post("/api/route/", PAYLOAD, format="json")
        self.assertEqual(response.status_code, 422)

    @patch("fuel_api.views.geocode_location", side_effect=requests.Timeout("timeout"))
    def test_external_failure(self, _geocode):
        response = self.client.post("/api/route/", PAYLOAD, format="json")
        self.assertEqual(response.status_code, 502)

    @patch("fuel_api.views.requests.get")
    def test_tile_proxy_serves_png(self, get):
        image = MagicMock()
        image.content = b"\x89PNG\r\n\x1a\nfake"
        image.raise_for_status.return_value = None
        get.return_value = image
        response = self.client.get("/tiles/4/3/6.png")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertEqual(response.content, image.content)
        self.assertEqual(get.call_count, 1)

    def test_tile_proxy_rejects_invalid_tile(self):
        self.assertEqual(self.client.get("/tiles/4/99/6.png").status_code, 404)

    def test_map_page_and_root_redirect(self):
        self.assertEqual(self.client.get("/map/").status_code, 200)
        response = self.client.get("/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/map/")
