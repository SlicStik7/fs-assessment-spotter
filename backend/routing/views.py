from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from .serializers import GeocodeQuerySerializer, PlaceSerializer
from .services.geocoding import search_places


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
