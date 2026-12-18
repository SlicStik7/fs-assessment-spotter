"""Three route options from Mapbox Directions, topped up with via-waypoint routes.

Mapbox returns the fastest route plus at most two alternatives, sometimes none. When we
have fewer than three, we request routes through points offset to either side of the
fastest route's midpoint and keep the ones that are genuinely different.
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal

from django.conf import settings
from django.core.cache import cache

from . import mapbox
from .geo import KM_PER_MILE, LatLon, LonLat, distance_km, fraction_near, offset_perpendicular, point_along

logger = logging.getLogger(__name__)

DIRECTIONS_PATH = "/directions/v5/mapbox/driving/"
TARGET_ROUTES = 3
ROUTE_IDS = ("A", "B", "C")
CACHE_SECONDS = 60 * 60

# Via-waypoint fill: offsets as a share of the straight-line origin→destination distance,
# tried left then right, smaller offset first. One request per attempt.
VIA_OFFSET_FRACTIONS = (0.12, 0.25)
MAX_VIA_REQUESTS = 4
OVERLAP_RADIUS_KM = 2.0
MAX_OVERLAP_SHARE = 0.85

LB_PER_METRIC_TON = 2204.62262
MAX_WEIGHT_TONS = 100.0  # the API accepts 0–100

RouteSource = Literal["mapbox", "via_waypoint"]


@dataclass(frozen=True)
class Route:
    """One route option. Segment arrays have one entry per pair of geometry points."""

    id: str
    label: str
    source: RouteSource
    distance_miles: float
    duration_seconds: float
    geometry: list[LonLat]
    segment_distances_m: list[float]
    segment_durations_s: list[float]


@dataclass(frozen=True)
class RouteOptions:
    routes: list[Route]
    fewer_than_three: bool
    reason: str | None


def get_route_options(
    origin: LatLon, destination: LatLon, depart_at: datetime, load_lb: float
) -> RouteOptions:
    """Up to three distinct routes, ids A/B/C by duration. Cached for 1 hour.

    The cache key uses coordinates rounded to 4 decimals (about 11 m), the load and the
    departure hour (UTC), because depart_at changes Mapbox's time-dependent durations.
    """
    if depart_at.tzinfo is None:
        raise ValueError("depart_at must be timezone-aware")
    if load_lb < 0:
        raise ValueError("load_lb must not be negative")

    depart_hour = depart_at.astimezone(UTC).strftime("%Y-%m-%dT%H")
    cache_key = (
        f"routes:v1:{origin.lat:.4f},{origin.lon:.4f}:{destination.lat:.4f},{destination.lon:.4f}"
        f":{load_lb:.0f}:{depart_hour}"
    )
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    options = _build_route_options(origin, destination, depart_at, load_lb)
    cache.set(cache_key, options, CACHE_SECONDS)
    return options


def _build_route_options(
    origin: LatLon, destination: LatLon, depart_at: datetime, load_lb: float
) -> RouteOptions:
    params = request_params(depart_at, load_lb)
    data = _fetch([origin.lonlat, destination.lonlat], {**params, "alternatives": "true"})
    routes = [parse_route(raw, "mapbox") for raw in data.get("routes", [])][:TARGET_ROUTES]
    if not routes:
        raise mapbox.NoRouteFound("Mapbox returned no routes")
    from_mapbox = len(routes)

    if len(routes) < TARGET_ROUTES:
        routes += _via_waypoint_routes(origin, destination, routes, params)

    routes.sort(key=lambda r: r.duration_seconds)
    routes = [
        replace(route, id=route_id, label=route.label or f"Route {route_id}")
        for route_id, route in zip(ROUTE_IDS, routes)
    ]
    if len(routes) == TARGET_ROUTES:
        return RouteOptions(routes=routes, fewer_than_three=False, reason=None)
    reason = (
        f"Mapbox returned {from_mapbox} route(s) and no further distinct route was found "
        f"through via points ({MAX_VIA_REQUESTS} extra requests at most)."
    )
    return RouteOptions(routes=routes, fewer_than_three=True, reason=reason)


def _via_waypoint_routes(
    origin: LatLon, destination: LatLon, existing: list[Route], params: dict[str, str]
) -> list[Route]:
    """Distinct routes through points offset from the fastest route's midpoint.

    Candidates go out in waves, one per offset size (left and right in parallel), so the
    wait is one round trip per wave rather than per request. They are judged in the fixed
    order 12% left, 12% right, 25% left, 25% right, so the result doesn't depend on timing.
    """
    fastest = min(existing, key=lambda r: r.duration_seconds)
    midpoint = point_along(fastest.geometry, 0.5)
    straight_km = distance_km(origin.lonlat, destination.lonlat)
    candidates = via_points(midpoint, origin.lonlat, destination.lonlat, straight_km)[:MAX_VIA_REQUESTS]
    waves = [candidates[i : i + 2] for i in range(0, len(candidates), 2)]
    found: list[Route] = []

    with ThreadPoolExecutor(max_workers=2) as pool:
        for wave in waves:
            if len(existing) + len(found) >= TARGET_ROUTES:
                break
            results = list(pool.map(lambda via: _try_via(origin, via, destination, params), wave))
            for candidate in results:
                if candidate is None or len(existing) + len(found) >= TARGET_ROUTES:
                    continue
                if is_duplicate(candidate, existing + found):
                    logger.info("Dropping via-point route: it overlaps an existing route")
                    continue
                found.append(candidate)
    return found


def _try_via(origin: LatLon, via: LonLat, destination: LatLon, params: dict[str, str]) -> Route | None:
    """The route through one via point, or None when that point gives no route."""
    try:
        data = _fetch([origin.lonlat, via, destination.lonlat], {**params, "alternatives": "false"})
    except (mapbox.NoRouteFound, mapbox.UpstreamError) as exc:
        logger.info("Skipping via point %s: %s", via, exc)
        return None
    if not data.get("routes"):
        return None
    return parse_route(data["routes"][0], "via_waypoint")


def via_points(
    midpoint: LonLat, origin: LonLat, destination: LonLat, straight_km: float
) -> list[LonLat]:
    """Candidate via points, in the order to try them: 12% left, 12% right, 25% left, 25% right."""
    return [
        offset_perpendicular(midpoint, origin, destination, fraction * straight_km, side)
        for fraction in VIA_OFFSET_FRACTIONS
        for side in (1, -1)
    ]


def is_duplicate(candidate: Route, existing: list[Route]) -> bool:
    """True if over 85% of the candidate lies within about 2 km of the existing routes."""
    share = fraction_near(candidate.geometry, [r.geometry for r in existing], OVERLAP_RADIUS_KM)
    return share > MAX_OVERLAP_SHARE


def request_params(depart_at: datetime, load_lb: float) -> dict[str, str]:
    """Query parameters shared by every Directions request for one trip."""
    params = {
        "geometries": "geojson",
        "overview": "full",
        "annotations": "distance,duration",
        "steps": "false",
        "max_weight": f"{gross_weight_tons(load_lb):.2f}",
    }
    # A departure in the past cannot be planned for; leave it out so Mapbox uses now.
    if depart_at > datetime.now(UTC):
        params["depart_at"] = depart_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return params


def gross_weight_tons(load_lb: float) -> float:
    """Truck gross weight (load + TRUCK_TARE_LB) in metric tons, capped at the API maximum."""
    return min((load_lb + settings.TRUCK_TARE_LB) / LB_PER_METRIC_TON, MAX_WEIGHT_TONS)


def parse_route(raw: dict[str, Any], source: RouteSource) -> Route:
    """Turn one Mapbox route object into a Route. The id is assigned later."""
    legs = raw.get("legs", [])
    distances: list[float] = []
    durations: list[float] = []
    for leg in legs:
        annotation = leg.get("annotation", {})
        distances += annotation.get("distance", [])
        durations += annotation.get("duration", [])
    return Route(
        id="",
        label=route_label(legs),
        source=source,
        distance_miles=raw["distance"] / 1000 / KM_PER_MILE,
        duration_seconds=raw["duration"],
        geometry=[(lon, lat) for lon, lat in raw["geometry"]["coordinates"]],
        segment_distances_m=distances,
        segment_durations_s=durations,
    )


_DIRECTION_SUFFIX = re.compile(r"\s+(?:north|south|east|west)(?:bound)?$", re.IGNORECASE)
_INTERSTATE = re.compile(r"^I[\s-]+(?=\d)")


def road_name(raw: str) -> str:
    """Tidy one road from a Mapbox summary: 'I 20 East' -> 'I-20', 'US 36' unchanged."""
    road = " ".join(raw.split())
    road = _DIRECTION_SUFFIX.sub("", road)
    return _INTERSTATE.sub("I-", road)


def route_label(legs: list[dict[str, Any]]) -> str:
    """Major roads from the leg summaries, tidied and de-duplicated in order, e.g. 'I-80, I-76'.

    Mapbox writes summaries like 'I 20 East, I 20'; without the direction both are the same road.
    """
    roads: list[str] = []
    for leg in legs:
        for raw in (leg.get("summary") or "").split(","):
            road = road_name(raw)
            if road and road not in roads:
                roads.append(road)
    return ", ".join(roads)


def _fetch(points: list[LonLat], params: dict[str, str]) -> dict[str, Any]:
    """One Directions request. Middle points are via points: no stop, no extra leg."""
    path = DIRECTIONS_PATH + ";".join(f"{lon:.6f},{lat:.6f}" for lon, lat in points)
    if len(points) > 2:
        params = {**params, "waypoints": f"0;{len(points) - 1}"}
    data = mapbox.get_json(path, params)
    if data.get("code") != "Ok":
        raise mapbox.UpstreamError(f"Unexpected Directions response code: {data.get('code')}")
    return data
