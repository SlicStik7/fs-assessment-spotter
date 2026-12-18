"""Thin views: validate the request, call a service, return its result.

Errors raised anywhere become {"error": {"code", "message"}} in api_errors.exception_handler.
"""

from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from .serializers import GeocodeQuerySerializer, HeatmapRequestSerializer, PlaceSerializer, PlanRequestSerializer
from .services.geocoding import search_places
from .services.heatmap import build_heatmap
from .services.plan import build_plan


@api_view(["GET"])
def health(request: Request) -> Response:
    """Liveness check for the frontend and the hosting platform."""
    return Response({"status": "ok"})


@api_view(["GET"])
def geocode(request: Request) -> Response:
    """Place autocomplete: GET /api/geocode/?q=chicago. Keeps the Mapbox token server-side."""
    query = GeocodeQuerySerializer(data=request.query_params)
    query.is_valid(raise_exception=True)
    places = search_places(query.validated_data["q"])
    return Response(PlaceSerializer(places, many=True).data)


@api_view(["POST"])
def plan(request: Request) -> Response:
    """Three routes with checkpoints, weather, risk and a recommendation. See the API contract."""
    serializer = PlanRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    return Response(build_plan(serializer.to_plan_request()))


@api_view(["POST"])
def heatmap(request: Request) -> Response:
    """Hourly risk scores (0-48 h) on a lattice around the plan's corridor. See the API contract."""
    serializer = HeatmapRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    return Response(build_heatmap(data["corridor"], data["depart_at"], data["load_lb"]))
