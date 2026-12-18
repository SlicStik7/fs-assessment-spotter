"""Turn service exceptions into JSON error responses, so views need no try/except."""

from __future__ import annotations

import logging
from typing import Any

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from .services import mapbox

logger = logging.getLogger(__name__)

_STATUS: dict[type[mapbox.MapboxError], int] = {
    mapbox.LocationNotFound: status.HTTP_404_NOT_FOUND,
    mapbox.NoRouteFound: status.HTTP_422_UNPROCESSABLE_ENTITY,
    mapbox.UpstreamError: status.HTTP_502_BAD_GATEWAY,
}


def exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    response = drf_exception_handler(exc, context)
    if response is not None or not isinstance(exc, mapbox.MapboxError):
        return response
    if isinstance(exc, mapbox.ConfigError):
        # Details stay in the server log; the client only learns the service is down.
        logger.error("Mapbox configuration error: %s", exc)
        return Response(
            {"detail": "Routing service is not configured."},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    return Response({"detail": str(exc)}, status=_STATUS.get(type(exc), status.HTTP_502_BAD_GATEWAY))
