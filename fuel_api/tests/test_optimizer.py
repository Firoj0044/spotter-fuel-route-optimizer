from django.test import SimpleTestCase, TestCase

from fuel_api.models import StateFuelPrice
from fuel_api.services.fuel_optimizer import (
    Candidate,
    NoFeasibleRouteError,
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
