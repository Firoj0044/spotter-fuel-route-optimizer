from unittest.mock import MagicMock, patch

from django.test import TestCase

from fuel_api.models import FuelStation, GeocodedLocation
from fuel_api.services.geocoding import (
    geocode_location, geocode_stations, parse_batch_response,
)

BATCH = (
    '"1","1 MAIN ST, SPRINGFIELD, IL, 62701","Match","Exact",'
    '"1 MAIN ST, SPRINGFIELD, IL, 62701","-89.6,39.8","76225813","L"\n'
    '"2","Exit 4, Bostic, NC, ","No_Match"\n'
)


class BatchParserTests(TestCase):
    def test_parses_match_and_no_match(self):
        results = parse_batch_response(BATCH)
        self.assertEqual(results["1"]["latitude"], 39.8)
        self.assertEqual(results["1"]["longitude"], -89.6)
        self.assertEqual(results["1"]["status"], "matched")
        self.assertEqual(results["2"]["status"], "no_match")
        self.assertIsNone(results["2"]["latitude"])


class StationBatchTests(TestCase):
    def test_batch_input_uses_five_columns(self):
        station = FuelStation.objects.create(
            opis_id=1, name="Stop", address="MAIN ST", city="Springfield",
            state="IL", rack_id="1", price_per_gallon=3.0,
        )
        response = MagicMock()
        response.text = (
            f'"{station.id}","MAIN ST, SPRINGFIELD, IL","Match","Non_Exact",'
            '"MAIN ST, SPRINGFIELD, IL, 62701","-89.6,39.8","",""\n'
        )
        with patch("fuel_api.services.geocoding.requests.post", return_value=response) as post:
            stats = geocode_stations()
        self.assertEqual(stats["matched"], 1)
        body = post.call_args.kwargs["files"]["addressFile"][1]
        columns = next(iter(body.splitlines())).split(",")
        self.assertEqual(len(columns), 5)
        station.refresh_from_db()
        self.assertEqual(station.latitude, 39.8)


class GeocodeLocationTests(TestCase):
    def test_success_is_cached(self):
        census = MagicMock()
        census.json.return_value = {
            "result": {"addressMatches": [{
                "matchedAddress": "Chicago, IL, USA",
                "coordinates": {"x": -87.62, "y": 41.88},
                "addressComponents": {"state": "IL"},
            }]}
        }
        with patch("fuel_api.services.geocoding.requests.get", return_value=census) as get:
            location = geocode_location("Chicago, IL, USA")
            self.assertEqual(location.state, "IL")
            self.assertEqual(location.latitude, 41.88)
            cached = geocode_location("Chicago, IL, USA")
            self.assertEqual(cached.longitude, -87.62)
            self.assertEqual(get.call_count, 1)
        self.assertEqual(GeocodedLocation.objects.filter(status="matched").count(), 1)

    def test_photon_fallback_matches_city(self):
        census = MagicMock()
        census.json.return_value = {"result": {"addressMatches": []}}
        photon = MagicMock()
        photon.json.return_value = {"features": [{
            "properties": {
                "name": "Chicago", "city": "Chicago", "state": "Illinois",
                "countrycode": "US",
            },
            "geometry": {"coordinates": [-87.62, 41.88]},
        }]}
        with patch(
            "fuel_api.services.geocoding.requests.get", side_effect=[census, photon]
        ) as get:
            location = geocode_location("Chicago, IL")
        self.assertEqual(get.call_count, 2)
        self.assertEqual(location.state, "IL")
        self.assertEqual((location.latitude, location.longitude), (41.88, -87.62))

    def test_failure_is_cached(self):
        empty = MagicMock()
        empty.json.return_value = {"result": {"addressMatches": []}}
        with patch("fuel_api.services.geocoding.requests.get", return_value=empty):
            with self.assertRaises(ValueError):
                geocode_location("Toronto, ON, Canada")
            with self.assertRaises(ValueError):
                geocode_location("Toronto, ON, Canada")
        record = GeocodedLocation.objects.get(query="Toronto, ON, Canada")
        self.assertEqual(record.status, "failed")
        self.assertTrue(record.error)
