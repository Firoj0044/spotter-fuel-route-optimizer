from unittest.mock import MagicMock, patch

from django.test import TestCase

from fuel_api.models import RouteCache
from fuel_api.services.routing import get_route

PAYLOAD = {
    "code": "Ok",
    "routes": [{
        "distance": 1609344.0,
        "duration": 36000.0,
        "geometry": {"type": "LineString", "coordinates": [[-87.62, 41.88], [-95.37, 29.76]]},
    }],
}


class RoutingTests(TestCase):
    def test_only_one_external_call_for_repeated_route(self):
        response = MagicMock()
        response.json.return_value = PAYLOAD
        with patch("fuel_api.services.routing.requests.get", return_value=response) as get:
            first = get_route(41.88, -87.62, 29.76, -95.37)
            second = get_route(41.88, -87.62, 29.76, -95.37)
            self.assertEqual(get.call_count, 1)
        self.assertEqual(first.provider, "osrm")
        self.assertEqual(second.provider, "cache:osrm")
        self.assertAlmostEqual(first.distance_miles, 1000.0, delta=1.0)
        self.assertEqual(second.duration_minutes, 600.0)
        self.assertEqual(RouteCache.objects.count(), 1)
