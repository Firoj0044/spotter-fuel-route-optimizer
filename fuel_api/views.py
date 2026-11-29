"""HTTP layer for route planning. All domain logic stays in ``services``."""

import requests
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from fuel_api.serializers import RouteRequestSerializer
from fuel_api.services.fuel_optimizer import (
    MILES_PER_GALLON,
    MAX_RANGE_MILES,
    MAX_STATION_DISTANCE_MILES,
    NoFeasibleRouteError,
    find_candidates,
    optimize_route,
)
from fuel_api.services.geocoding_qc import DEFAULT_CANDIDATE_MODE
from fuel_api.services.geocoding import geocode_location
from fuel_api.services.routing import get_route


class RouteApiView(APIView):
    """POST /api/route/ - plan a USA trip with cost-optimal fuel stops."""

    def post(self, request):
        """Validate input, resolve the route and return an auditable plan."""
        serializer = RouteRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {
                    "success": False,
                    "error": "Invalid request",
                    "details": serializer.errors,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        start_query = serializer.validated_data["start_location"].strip()
        destination_query = serializer.validated_data["destination"].strip()
        station_quality = serializer.validated_data.get(
            "station_quality", DEFAULT_CANDIDATE_MODE
        )
        try:
            start = geocode_location(start_query)
            destination = geocode_location(destination_query)
            route = get_route(
                start.latitude, start.longitude,
                destination.latitude, destination.longitude,
            )
            candidates = find_candidates(
                route.coordinates,
                route.distance_miles,
                station_quality=station_quality,
            )
            plan = optimize_route(start.state, route.distance_miles, candidates)
        except requests.RequestException as exc:
            return Response(
                {"success": False, "error": f"External service unavailable: {exc}"},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        except ValueError as exc:
            return Response(
                {"success": False, "error": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except NoFeasibleRouteError as exc:
            return Response(
                {"success": False, "error": str(exc)},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )

        return Response({
            "success": True,
            "route": {
                "distance_miles": round(route.distance_miles, 1),
                "duration_minutes": round(route.duration_minutes, 1),
                "geometry": {"type": "LineString", "coordinates": route.coordinates},
                "provider": route.provider,
            },
            "vehicle": {
                "max_range_miles": int(MAX_RANGE_MILES),
                "miles_per_gallon": int(MILES_PER_GALLON),
                "fuel_capacity_gallons": int(MAX_RANGE_MILES / MILES_PER_GALLON),
            },
            "candidate_set": {
                "station_quality": station_quality,
                "default_station_quality": DEFAULT_CANDIDATE_MODE,
                "verified_only": station_quality == DEFAULT_CANDIDATE_MODE,
                "candidate_count": len(candidates),
                "max_distance_miles": MAX_STATION_DISTANCE_MILES,
                "description": (
                    "Verified, address-consistent stations within "
                    f"{MAX_STATION_DISTANCE_MILES:g} miles of the route."
                    if station_quality == DEFAULT_CANDIDATE_MODE
                    else "Diagnostic mode using ambiguous stations only; not used by default."
                ),
            },
            "start": {
                "query": start.query,
                "display_name": start.display_name,
                "state": start.state,
                "latitude": round(start.latitude, 6),
                "longitude": round(start.longitude, 6),
            },
            "destination": {
                "query": destination.query,
                "display_name": destination.display_name,
                "state": destination.state,
                "latitude": round(destination.latitude, 6),
                "longitude": round(destination.longitude, 6),
            },
            "fuel_stops": plan["fuel_stops"],
            "cost_breakdown": plan["cost_breakdown"],
            "total_gallons": plan["total_gallons"],
            "total_fuel_cost": plan["total_fuel_cost"],
            "max_leg_miles": plan["max_leg_miles"],
            "fuel_accounting": {
                "initial_fuel_gallons": plan["initial_fuel_gallons"],
                "ending_fuel_gallons": plan["ending_fuel_gallons"],
                "total_fuel_consumed_gallons": plan["total_fuel_consumed_gallons"],
                "total_fuel_purchased_gallons": plan["total_fuel_purchased_gallons"],
            },
            "currency": "USD",
            "assumptions": [
                "Vehicle starts with 0 gallons and ends with 0 gallons; fuel for each leg is bought at the leg's source.",
                "First-leg fuel is priced at the departure state median from the CSV because no origin station is supplied.",
                "At each selected stop the plan buys exactly the fuel needed for the next leg; tank capacity is 50 gallons (500 miles at 10 MPG).",
                "Total fuel consumed equals miles / 10; purchased fuel is tracked separately in fuel_accounting.",
                "Default planning uses only verified, address-consistent stations within 5 miles of the route; ambiguous or low-confidence records are excluded unless station_quality='ambiguous' is requested for inspection.",
                "Equal-cost chains are resolved deterministically: fewest fuel stops, then the earliest station along the route.",
            ],
        })
