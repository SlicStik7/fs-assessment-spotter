"""Place search (Mapbox Geocoding v6 forward), used by autocomplete and the route CLI."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.core.cache import cache

from . import mapbox

MIN_QUERY_LENGTH = 3
MAX_QUERY_LENGTH = 256  # Mapbox's limit
MAX_LIMIT = 10  # Mapbox's limit
CACHE_SECONDS = 24 * 60 * 60
FORWARD_PATH = "/search/geocode/v6/forward"


@dataclass(frozen=True)
class Place:
    name: str
    full_address: str
    lat: float
    lon: float


def normalize_query(query: str) -> str:
    """Lower-case, collapse whitespace and drop semicolons (Mapbox rejects them)."""
    return " ".join(query.replace(";", " ").split()).casefold()


def search_places(query: str, limit: int = 5) -> list[Place]:
    """Places matching `query` in GEOCODE_COUNTRIES, best match first. Cached for 24 h."""
    normalized = normalize_query(query)
    if not MIN_QUERY_LENGTH <= len(normalized) <= MAX_QUERY_LENGTH:
        raise ValueError(f"Query must be {MIN_QUERY_LENGTH}–{MAX_QUERY_LENGTH} characters")
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"limit must be 1–{MAX_LIMIT}")

    countries = settings.GEOCODE_COUNTRIES
    digest = hashlib.sha256(f"{countries}|{limit}|{normalized}".encode()).hexdigest()
    cache_key = f"geocode:v1:{digest}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    data = mapbox.get_json(
        FORWARD_PATH,
        {"q": normalized, "country": countries, "limit": str(limit), "autocomplete": "true"},
    )
    places = parse_places(data)
    cache.set(cache_key, places, CACHE_SECONDS)
    return places


def find_place(query: str) -> Place:
    """The best match for `query`, or LocationNotFound."""
    places = search_places(query, limit=1)
    if not places:
        raise mapbox.LocationNotFound(f"No place found for {query!r}")
    return places[0]


def parse_places(data: dict[str, Any]) -> list[Place]:
    """Turn a Geocoding v6 FeatureCollection into Places, skipping malformed features."""
    places = []
    for feature in data.get("features", []):
        props = feature.get("properties", {})
        coords = props.get("coordinates") or {}
        lat, lon = coords.get("latitude"), coords.get("longitude")
        if lat is None or lon is None:
            geometry = (feature.get("geometry") or {}).get("coordinates") or []
            if len(geometry) != 2:
                continue
            lon, lat = geometry
        name = props.get("name") or ""
        full_address = props.get("full_address") or ", ".join(
            part for part in (name, props.get("place_formatted")) if part
        )
        places.append(Place(name=name, full_address=full_address, lat=float(lat), lon=float(lon)))
    return places
