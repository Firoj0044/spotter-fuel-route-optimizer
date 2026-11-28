from django.test import TestCase

from fuel_api.models import FuelStation
from fuel_api.services.geocoding_qc import (
    city_matches,
    is_ambiguous_station,
    is_verified_station,
    matched_city_consistent,
    normalize_candidate_mode,
    normalize_name,
    poi_name_score,
    usable_status,
    valid_coordinates_for_state,
    verified_address_consistent,
)


class CoordinateValidationTests(TestCase):
    def test_lower_48_coordinates_accepted(self):
        self.assertTrue(valid_coordinates_for_state("IL", 41.88, -87.62))

    def test_alaska_and_hawaii_ranges_accepted(self):
        self.assertTrue(valid_coordinates_for_state("AK", 61.2, -149.9))
        self.assertTrue(valid_coordinates_for_state("HI", 21.3, -157.8))

    def test_invalid_or_wrong_country_coordinates_rejected(self):
        self.assertFalse(valid_coordinates_for_state("IL", 91.0, -87.0))
        self.assertFalse(valid_coordinates_for_state("IL", 41.0, -10.0))
        self.assertFalse(valid_coordinates_for_state("IL", "bad", -87.0))


class StationMatchingTests(TestCase):
    def test_name_normalization_strips_numbers_and_punctuation(self):
        self.assertEqual(normalize_name("Pilot #1243, Inc."), "PILOT INC")

    def test_poi_exact_and_fuzzy_scores(self):
        self.assertEqual(poi_name_score("Pilot Travel Center", "PILOT TRAVEL CENTER"), (10, "poi_exact"))
        self.assertEqual(poi_name_score("Pilot Travel Center #1243", "Pilot Travel Center"), (10, "poi_exact"))
        score, quality = poi_name_score("Pilot Travel Center", "Pilot Travel Center Gila Bend")
        self.assertEqual(quality, "poi_fuzzy")
        self.assertGreater(score, 0)

    def test_city_comparison_handles_missing_or_too_short_value(self):
        self.assertTrue(city_matches("Nashville", "Nashville IL"))
        self.assertFalse(city_matches("Springfield", "Nashville"))
        self.assertIsNone(city_matches("", "Nashville"))
        self.assertIsNone(city_matches("i", "Dilley"))

    def test_matched_address_city_consistency(self):
        self.assertTrue(matched_city_consistent(
            "US HWY 59 & FM 989, TEXARKANA, TX, 75501", "Texarkana", "TX"
        ))
        self.assertFalse(matched_city_consistent(
            "STATE RTE 148 & W STATE ST, HERRIN, IL, 62948", "Mount Vernon", "IL"
        ))
        self.assertFalse(matched_city_consistent(
            "MAIN ST, SPRINGFIELD, IL, 62701", "Nashville", "TN"
        ))

    def test_default_optimizer_gate_is_verified_only(self):
        self.assertTrue(usable_status("matched"))
        self.assertFalse(usable_status("ambiguous"))
        self.assertFalse(usable_status("no_match"))
        self.assertTrue(usable_status("ambiguous", mode="ambiguous"))

    def test_match_quality_gates_exclude_ambiguous_and_mismatches(self):
        self.assertTrue(is_verified_station("matched", "exact"))
        self.assertTrue(is_verified_station("matched", "poi_exact"))
        self.assertTrue(is_verified_station("matched", "poi_fuzzy"))
        self.assertFalse(is_verified_station("ambiguous", "non_exact"))
        self.assertFalse(is_verified_station("matched", "city_mismatch"))
        self.assertTrue(is_ambiguous_station("ambiguous", "non_exact"))
        self.assertTrue(is_ambiguous_station("ambiguous", "city_mismatch"))

    def test_verified_record_requires_positive_city_evidence(self):
        self.assertTrue(verified_address_consistent(
            "matched", "poi_exact", "Pilot, Midland, TX (way/1)", "Midland", "TX"
        ))
        self.assertFalse(verified_address_consistent(
            "matched", "poi_exact", "Shell, i, TX (node/1)", "Dilley", "TX"
        ))
        self.assertFalse(verified_address_consistent(
            "matched", "exact", "Main St, Herrin, IL, 62948", "Mount Vernon", "IL"
        ))

    def test_candidate_mode_is_validated(self):
        self.assertEqual(normalize_candidate_mode("VERIFIED"), "verified")
        self.assertEqual(normalize_candidate_mode("ambiguous"), "ambiguous")
        with self.assertRaises(ValueError):
            normalize_candidate_mode("all")


class GeocodingPersistenceTests(TestCase):
    def test_provider_and_quality_are_saved(self):
        station = FuelStation.objects.create(
            opis_id=999999, name="Test Stop", address="I-1 EXIT 1", city="Test",
            state="IL", price_per_gallon=3.0, latitude=41.0, longitude=-89.0,
            geocode_status="ambiguous", match_quality="non_exact",
            geocode_provider="US Census Batch", matched_address="I-1, Test, IL",
        )
        saved = FuelStation.objects.get(id=station.id)
        self.assertEqual(saved.geocode_provider, "US Census Batch")
        self.assertEqual(saved.match_quality, "non_exact")
        self.assertEqual(saved.geocode_status, "ambiguous")
        self.assertEqual(saved.opis_id, 999999)
