from unittest.mock import MagicMock, patch

from django.test import TestCase

from fuel_api.models import GeocodedLocation
from fuel_api.services.geocoding import geocode_location, parse_batch_response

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
