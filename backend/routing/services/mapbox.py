"""Thin HTTP client for the Mapbox APIs: the only code that handles MAPBOX_TOKEN.

The token travels only in the outgoing query string. It is never logged and never put
in an exception message. requests' own exceptions embed the full URL, token included,
so they are replaced (not chained) by our exceptions.
"""

from __future__ import annotations

import logging
from typing import Any

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

BASE_URL = "https://api.mapbox.com"
TIMEOUT_SECONDS = 10
# One session reuses TLS connections: about 1 s saved per request after the first.
_session = requests.Session()

# Directions reports these with HTTP 200 and a `code` in the body.
_NO_ROUTE_CODES = {"NoRoute", "NoSegment"}


class MapboxError(Exception):
    """Base class for every Mapbox failure."""


class ConfigError(MapboxError):
    """The server is misconfigured: no token, or Mapbox rejected it."""


class LocationNotFound(MapboxError):
    """Geocoding found no match for a place."""


class NoRouteFound(MapboxError):
    """Mapbox found no drivable route between the points."""


class UpstreamError(MapboxError):
    """Mapbox was unreachable, slow, rate-limited or failing."""


class RateLimited(UpstreamError):
    """Mapbox answered HTTP 429: too many requests."""


def get_json(path: str, params: dict[str, str]) -> dict[str, Any]:
    """GET a Mapbox endpoint and return its JSON body, or raise a MapboxError."""
    token = settings.MAPBOX_TOKEN
    if not token:
        raise ConfigError("MAPBOX_TOKEN is not set")

    try:
        response = _session.get(
            BASE_URL + path, params={**params, "access_token": token}, timeout=TIMEOUT_SECONDS
        )
    except requests.Timeout:
        raise UpstreamError(f"Mapbox did not respond within {TIMEOUT_SECONDS} s") from None
    except requests.RequestException as exc:
        raise UpstreamError(f"Could not reach Mapbox ({type(exc).__name__})") from None

    try:
        body: dict[str, Any] = response.json()
    except ValueError:
        body = {}

    code = body.get("code")
    if code in _NO_ROUTE_CODES:
        raise NoRouteFound(f"Mapbox found no route ({code})")
    if response.ok:
        if not body:
            raise UpstreamError("Mapbox returned an unreadable response")
        return body

    status = response.status_code
    logger.warning("Mapbox %s returned HTTP %s (%s)", _endpoint(path), status, code)
    if status in (401, 403):
        raise ConfigError(f"Mapbox rejected the token (HTTP {status})")
    if status == 429:
        raise RateLimited("Mapbox rate limit exceeded; try again shortly")
    if status >= 500:
        raise UpstreamError(f"Mapbox is unavailable (HTTP {status})")
    message = str(body.get("message") or code or "invalid request").replace(token, "***")
    raise UpstreamError(f"Mapbox rejected the request (HTTP {status}: {message})")


def _endpoint(path: str) -> str:
    """The API part of a path, without coordinates or search text, for logs."""
    return "/".join(path.split("/")[:5])
