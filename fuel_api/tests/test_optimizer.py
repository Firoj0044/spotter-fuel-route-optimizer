from django.test import SimpleTestCase, TestCase

from fuel_api.models import FuelStation, StateFuelPrice
from fuel_api.services.fuel_optimizer import (
    MAX_STATION_DISTANCE_MILES,
    Candidate,
    NoFeasibleRouteError,
    find_candidates,
    haversine_miles,
    optimize_route,
    project_onto_route,
    simplify_geometry,
)


def candidate(station_id, along, price):
    return Candidate(
        station_id=station_id, name=f"Stop {station_id}", address="EXIT 1",
        city="Town", state="IL", latitude=40.0, longitude=-89.0,
        price_per_gallon=price, along_miles=along, off_route_miles=2.0,
    )


class GeometryTests(SimpleTestCase):
    def test_haversine_known_distance(self):
        self.assertAlmostEqual(
            haversine_miles((0.0, 0.0), (0.0, 1.0)), 69.0, delta=1.0
        )

    def test_projection_finds_position_and_off_route_distance(self):
        geometry = [[0.0, 0.0], [1.0, 0.0], [2.0, 0.0]]
        along, off = project_onto_route((0.1, 1.0), geometry)
        self.assertAlmostEqual(along, 69.0, delta=2.0)
        self.assertLess(off, 7.0)

    def test_simplify_geometry_keeps_endpoints(self):
        geometry = [[float(i), 0.0] for i in range(100)]
        simplified = simplify_geometry(geometry, max_points=10)
        self.assertLessEqual(len(simplified), 11)
        self.assertEqual(simplified[0], geometry[0])
        self.assertEqual(simplified[-1], geometry[-1])


class OptimizerTests(TestCase):
    def setUp(self):
        StateFuelPrice.objects.create(state="IL", median_price=3.0, sample_count=1)
        StateFuelPrice.objects.create(state="US", median_price=3.0, sample_count=1)

    def test_cheapest_chain_and_fuel_totals(self):
        plan = optimize_route(
            "IL", 1000.0, [candidate(1, 200.0, 2.5), candidate(2, 600.0, 2.0)]
        )
        self.assertEqual(len(plan["fuel_stops"]), 2)
        self.assertEqual(plan["total_gallons"], 100.0)
        self.assertEqual(plan["total_fuel_cost"], 240.0)
        self.assertEqual(plan["fuel_stops"][0]["gallons_required"], 40.0)
        self.assertEqual(plan["fuel_stops"][0]["miles_from_previous_stop"], 200.0)
        self.assertEqual(plan["fuel_stops"][0]["miles_to_next_stop"], 400.0)
        self.assertEqual(plan["initial_fuel_gallons"], 0.0)
        self.assertEqual(plan["ending_fuel_gallons"], 0.0)
        self.assertEqual(plan["total_fuel_consumed_gallons"], 100.0)
        self.assertEqual(plan["total_fuel_purchased_gallons"], 100.0)

    def test_selected_stop_reports_off_route_distance(self):
        plan = optimize_route(
            "IL", 1000.0, [candidate(1, 200.0, 2.5), candidate(2, 600.0, 2.0)]
        )
        self.assertEqual(plan["fuel_stops"][0]["off_route_miles"], 2.0)

    def test_cost_breakdown_sums_to_total(self):
        plan = optimize_route(
            "IL", 1000.0, [candidate(1, 200.0, 2.5), candidate(2, 600.0, 2.0)]
        )
        self.assertEqual(len(plan["cost_breakdown"]), 3)
        self.assertEqual(plan["cost_breakdown"][0]["segment"], "departure")
        self.assertAlmostEqual(
            sum(item["cost_usd"] for item in plan["cost_breakdown"]),
            plan["total_fuel_cost"],
            places=2,
        )

    def test_every_leg_is_at_most_500_miles(self):
        plan = optimize_route(
            "IL", 1200.0, [candidate(1, 350.0, 2.5), candidate(2, 750.0, 2.5)]
        )
        for stop in plan["fuel_stops"]:
            self.assertLessEqual(stop["miles_from_previous_stop"], 500.0)
            self.assertLessEqual(stop["miles_to_next_stop"], 500.0)

    def test_no_feasible_chain_raises(self):
        with self.assertRaises(NoFeasibleRouteError):
            optimize_route("IL", 1200.0, [candidate(1, 100.0, 2.5)])

    def test_zero_distance_raises(self):
        with self.assertRaises(NoFeasibleRouteError):
            optimize_route("IL", 0.0, [])

    def test_flagged_city_mismatch_is_not_a_candidate(self):
        geometry = [[-90.0, 40.0], [-89.0, 40.0]]
        FuelStation.objects.create(
            opis_id=1, name="Good", address="Main St", city="A", state="IL",
            price_per_gallon=3.0, latitude=40.0, longitude=-89.9,
            geocode_status="matched", match_quality="exact",
        )
        FuelStation.objects.create(
            opis_id=2, name="Bad", address="Main St", city="B", state="IL",
            price_per_gallon=2.0, latitude=40.0, longitude=-89.8,
            geocode_status="ambiguous", match_quality="city_mismatch",
        )
        results = find_candidates(geometry, distance_miles=69.0)
        self.assertEqual([item.name for item in results], ["Good"])

    def test_default_candidates_exclude_every_ambiguous_quality(self):
        geometry = [[-90.0, 40.0], [-89.0, 40.0]]
        FuelStation.objects.create(
            opis_id=11, name="Verified", address="Main St", city="A", state="IL",
            price_per_gallon=3.0, latitude=40.0, longitude=-89.9,
            geocode_status="matched", match_quality="poi_fuzzy",
        )
        for index, quality in enumerate(
            ["ambiguous", "non_exact", "city_mismatch"], start=12
        ):
            FuelStation.objects.create(
                opis_id=index, name=f"Low {quality}", address="Exit 1",
                city="A", state="IL", price_per_gallon=1.0,
                latitude=40.0, longitude=-89.8 - index / 1000.0,
                geocode_status="ambiguous", match_quality=quality,
            )

        default_results = find_candidates(geometry, distance_miles=69.0)
        self.assertEqual([item.name for item in default_results], ["Verified"])

    def test_candidate_finder_keeps_only_stations_inside_proximity_corridor(self):
        geometry = [[-90.0, 40.0], [-89.0, 40.0]]
        common = dict(
            address="EXIT 1", city="Town", state="IL", price_per_gallon=3.0,
            longitude=-89.9, geocode_status="matched", match_quality="exact",
        )
        FuelStation.objects.create(opis_id=31, name="Near", latitude=40.02, **common)
        FuelStation.objects.create(opis_id=32, name="Far", latitude=40.09, **common)

        results = find_candidates(geometry, distance_miles=69.0)
        self.assertEqual([item.name for item in results], ["Near"])
        self.assertLessEqual(results[0].off_route_miles, MAX_STATION_DISTANCE_MILES)

    def test_ambiguous_mode_is_opt_in_and_diagnostic_only(self):
        geometry = [[-90.0, 40.0], [-89.0, 40.0]]
        FuelStation.objects.create(
            opis_id=21, name="Verified", address="Main St", city="A", state="IL",
            price_per_gallon=3.0, latitude=40.0, longitude=-89.9,
            geocode_status="matched", match_quality="exact",
        )
        FuelStation.objects.create(
            opis_id=22, name="Low Confidence", address="Exit 1", city="A",
            state="IL", price_per_gallon=2.0, latitude=40.0, longitude=-89.8,
            geocode_status="ambiguous", match_quality="non_exact",
        )

        default_results = find_candidates(geometry, distance_miles=69.0)
        diagnostic_results = find_candidates(
            geometry, distance_miles=69.0, station_quality="ambiguous"
        )
        self.assertEqual([item.name for item in default_results], ["Verified"])
        self.assertEqual([item.name for item in diagnostic_results], ["Low Confidence"])

    def test_invalid_candidate_mode_raises(self):
        geometry = [[-90.0, 40.0], [-89.0, 40.0]]
        with self.assertRaises(ValueError):
            find_candidates(geometry, distance_miles=69.0, station_quality="all")
