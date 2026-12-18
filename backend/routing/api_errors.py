"""Every API error as one JSON shape: {"error": {"code": ..., "message": ...}}.

Validation errors add "fields": {"path": ["message", ...]}. Messages are user-facing;
details of server-side failures go to the log, never to the client: no tracebacks, no token.
"""

from __future__ import annotations

import logging
from typing import Any

from django.http import Http404, HttpRequest, JsonResponse
from rest_framework import exceptions, status
from rest_framework.response import Response

from .services import mapbox
from .services.heatmap import CorridorTooLarge
from .services.plan import PlanInputError
from .services.weather import WeatherBusy, WeatherUnavailable

logger = logging.getLogger(__name__)

ROUTING_BUSY = "Routing service is busy, try again in a minute."
ROUTING_UNAVAILABLE = "Routing service is unavailable right now, try again in a minute."
WEATHER_BUSY = "Weather service is busy, try again in a minute."
NOT_CONFIGURED = "Routing service is not configured."
SERVER_ERROR = "Something went wrong on our side. Please try again."

# Field paths shown to users with a readable name in front of the message.
FIELD_LABELS = {
    "origin": "Origin",
    "destination": "Destination",
    "depart_at": "Departure time",
    "load_lb": "Load weight",
    "interval_miles": "Checkpoint interval",
    "apply_hos": "Hours-of-service setting",
    "corridor": "Corridor",
    "q": "Search",
}


def error_body(code: str, message: str, fields: dict[str, list[str]] | None = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if fields:
        error["fields"] = fields
    return {"error": error}


def error_response(http_status: int, code: str, message: str, fields: dict[str, list[str]] | None = None) -> Response:
    return Response(error_body(code, message, fields), status=http_status)


def exception_handler(exc: Exception, context: dict[str, Any]) -> Response:
    """DRF exception handler: maps every exception, including unexpected ones, to the error shape."""
    if isinstance(exc, exceptions.ValidationError):
        fields = flatten_errors(exc.detail)
        return error_response(400, "invalid_request", first_message(fields), fields)
    if isinstance(exc, exceptions.ParseError):
        return error_response(400, "malformed_request", "The request body is not valid JSON.")
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    if isinstance(exc, exceptions.APIException):  # 404, 405, 415 and the like
        return error_response(exc.status_code, exc.default_code, str(exc.detail))

    if isinstance(exc, PlanInputError):
        return error_response(400, exc.code, str(exc))
    if isinstance(exc, CorridorTooLarge):
        return error_response(400, "corridor_too_large", str(exc))

    if isinstance(exc, mapbox.LocationNotFound):
        return error_response(404, "location_not_found", str(exc))
    if isinstance(exc, mapbox.NoRouteFound):
        return error_response(404, "no_route", "No drivable route was found between these places.")
    if isinstance(exc, mapbox.ConfigError):
        logger.error("Mapbox configuration error: %s", exc)
        return error_response(503, "service_not_configured", NOT_CONFIGURED)
    if isinstance(exc, mapbox.RateLimited):
        logger.warning("Mapbox rate limit: %s", exc)
        return error_response(503, "routing_busy", ROUTING_BUSY)
    if isinstance(exc, mapbox.MapboxError):
        logger.warning("Mapbox unavailable: %s", exc)
        return error_response(503, "routing_unavailable", ROUTING_UNAVAILABLE)
    if isinstance(exc, WeatherBusy):
        logger.warning("Open-Meteo rate limit: %s", exc)
        return error_response(503, "weather_busy", WEATHER_BUSY)
    if isinstance(exc, WeatherUnavailable):
        logger.warning("Weather unavailable: %s", exc)
        return error_response(503, "weather_unavailable", f"Weather data is unavailable: {exc}")

    logger.exception("Unhandled error in %s", context.get("view"))
    return error_response(status.HTTP_500_INTERNAL_SERVER_ERROR, "server_error", SERVER_ERROR)


def flatten_errors(detail: Any, path: str = "") -> dict[str, list[str]]:
    """{"origin": {"non_field_errors": ["..."]}} -> {"origin": ["..."]}; nested paths use dots."""
    if isinstance(detail, dict):
        flat: dict[str, list[str]] = {}
        for key, value in detail.items():
            child = path if key in ("non_field_errors", "detail") else (f"{path}.{key}" if path else str(key))
            for child_path, messages in flatten_errors(value, child).items():
                flat.setdefault(child_path, []).extend(messages)
        return flat
    if isinstance(detail, list):
        flat = {}
        for item in detail:
            for child_path, messages in flatten_errors(item, path).items():
                flat.setdefault(child_path, []).extend(messages)
        return flat
    return {path or "request": [str(detail)]}


def first_message(fields: dict[str, list[str]]) -> str:
    """The first error, prefixed with a readable field name unless it already starts with it."""
    if not fields:
        return "The request is not valid."
    path, messages = next(iter(fields.items()))
    message = messages[0]
    top = path.split(".")[0]
    label = FIELD_LABELS.get(top)
    if label is None or message.startswith(label):
        return message
    if top in ("origin", "destination") and "." in path:
        label = f"{label} {path.split('.', 1)[1]}"
    return f"{label}: {message}"


# --- Django-level handlers (URLs outside the API views) --------------------------------


def not_found(request: HttpRequest, exception: Exception | None = None) -> JsonResponse:
    return JsonResponse(error_body("not_found", "Not found."), status=404)


def server_error(request: HttpRequest) -> JsonResponse:
    return JsonResponse(error_body("server_error", SERVER_ERROR), status=500)
