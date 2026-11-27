import requests
from django.core.cache import cache
from django.http import HttpResponse
from django.views import View
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from fuel_api.serializers import RouteRequestSerializer
from fuel_api.services.fuel_optimizer import (
    MILES_PER_GALLON,
    MAX_RANGE_MILES,
    NoFeasibleRouteError,
    find_candidates,
    optimize_route,
)
from fuel_api.services.geocoding import geocode_location
from fuel_api.services.routing import get_route


class RouteApiView(APIView):
    """POST /api/route/ - plan a USA trip with cost-optimal fuel stops."""

    def post(self, request):
        serializer = RouteRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {"success": False, "error": "start_location and destination are required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        start_query = serializer.validated_data["start_location"].strip()
        destination_query = serializer.validated_data["destination"].strip()
        try:
            start = geocode_location(start_query)
            destination = geocode_location(destination_query)
            route = get_route(
                start.latitude, start.longitude,
                destination.latitude, destination.longitude,
            )
            candidates = find_candidates(route.coordinates, route.distance_miles)
            plan = optimize_route(start.state, route.distance_miles, candidates)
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
        except requests.RequestException as exc:
            return Response(
                {"success": False, "error": f"External service unavailable: {exc}"},
                status=status.HTTP_502_BAD_GATEWAY,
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
            "total_gallons": plan["total_gallons"],
            "total_fuel_cost": plan["total_fuel_cost"],
            "currency": "USD",
            "assumptions": [
                "The vehicle departs with a full 50-gallon tank.",
                "Fuel used before the first stop is priced at the departure state median.",
                "Each stop refills the tank; 10 MPG and a 500-mile range are enforced.",
            ],
        })


class TileProxyView(View):
    """Serve OSM tiles from this origin so the map works without CDN access."""

    TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    USER_AGENT = "SmartFuelRouteOptimizer/1.0 (contact: hire@example.com)"
    CACHE_SECONDS = 60 * 60 * 24 * 7

    def get(self, request, z, x, y):
        z, x, y = int(z), int(x), int(y)
        if not (0 <= z <= 19 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
            return HttpResponse(status=404)
        cache_key = f"osm-tile:{z}:{x}:{y}"
        content = cache.get(cache_key)
        if content is None:
            try:
                upstream = requests.get(
                    self.TILE_URL.format(z=z, x=x, y=y),
                    headers={"User-Agent": self.USER_AGENT},
                    timeout=(5, 15),
                )
                upstream.raise_for_status()
                content = upstream.content
            except requests.RequestException:
                return HttpResponse(status=502)
            cache.set(cache_key, content, self.CACHE_SECONDS)
        response = HttpResponse(content, content_type="image/png")
        response["Cache-Control"] = f"public, max-age={self.CACHE_SECONDS}"
        return response
