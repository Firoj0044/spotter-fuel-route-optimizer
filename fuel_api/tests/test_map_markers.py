from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


class MapMarkerTests(SimpleTestCase):
    def test_orange_circle_layer_is_removed(self):
        source = (settings.BASE_DIR / "static/fuel_api/map.js").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("stops-circle", source)
        self.assertNotIn("#f79009", source)
        self.assertIn("fuel-stop-marker", source)
        self.assertIn("/static/fuel_api/fuel-station.svg", source)

    def test_popup_shows_required_stop_details(self):
        source = (settings.BASE_DIR / "static/fuel_api/map.js").read_text(
            encoding="utf-8"
        )
        self.assertIn("per gallon", source)
        self.assertIn("Distance from route", source)
        self.assertIn("stop.address", source)

    def test_fuel_station_icon_asset_exists(self):
        icon = settings.BASE_DIR / "static/fuel_api/fuel-station.svg"
        self.assertTrue(icon.exists())
        self.assertIn("<svg", icon.read_text(encoding="utf-8"))
