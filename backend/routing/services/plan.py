"""Trip plan: routes -> checkpoints -> weather -> risk -> ranking, shaped for the API.

The response shape is the "API contract" in CLAUDE.md: change both together.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from django.conf import settings

from . import geocoding
from .checkpoints import METERS_PER_MILE, Checkpoint, build_checkpoints
from .directions import Route, get_route_options
from .geo import KM_PER_MILE, LatLon, LonLat, distance_km, resample, simplify_indices
from .mapbox import LocationNotFound
from .risk import (
    CheckpointRisk,
    RiskLevel,
    RouteOption,
    RouteRiskSummary,
    WeatherSample,
    classify_checkpoint,
    rank_routes,
    summarize_route,
)
from .weather import get_samples

SIMPLIFY_TOLERANCE_DEG = 0.0005  # about 50 m: invisible on the map, far fewer points
CORRIDOR_SPACING_KM = 15
MIN_TRIP_MILES = 1.0
# Route points closer than this to a checkpoint are that checkpoint (float noise, ~2 mm).
SAME_POINT_MILES = 1e-6
LEVEL_LABELS = [level.label for level in RiskLevel]


class PlanInputError(ValueError):
    """A request that passed field validation but cannot be planned."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class PlaceInput:
    """Either coordinates from autocomplete (lat, lon, optional name) or free text (query)."""

    lat: float | None = None
    lon: float | None = None
    name: str | None = None
    query: str | None = None


@dataclass(frozen=True)
class PlanRequest:
    origin: PlaceInput
    destination: PlaceInput
    depart_at: datetime  # timezone-aware, inside the departure window
    load_lb: int
    interval_miles: int
    apply_hos: bool


@dataclass(frozen=True)
class ResolvedPlace:
    name: str
    lat: float
    lon: float

    @property
    def lonlat(self) -> LonLat:
        return (self.lon, self.lat)


@dataclass(frozen=True)
class EvaluatedRoute:
    route: Route
    checkpoints: list[Checkpoint]
    samples: list[WeatherSample]
    risks: list[CheckpointRisk]
    summary: RouteRiskSummary

    @property
    def elapsed_seconds(self) -> float:
        return self.checkpoints[-1].elapsed_seconds


def build_plan(request: PlanRequest) -> dict[str, Any]:
    """Plan a trip and return the JSON-ready response."""
    started = time.perf_counter()
    origin = resolve_place(request.origin, "Origin")
    destination = resolve_place(request.destination, "Destination")
    if distance_km(origin.lonlat, destination.lonlat) < MIN_TRIP_MILES * KM_PER_MILE:
        raise PlanInputError("same_location", "Origin and destination are less than 1 mile apart.")

    options = get_route_options(
        LatLon(origin.lat, origin.lon), LatLon(destination.lat, destination.lon), request.depart_at, request.load_lb
    )
    checkpoints = [
        build_checkpoints(route, request.interval_miles, request.depart_at, request.apply_hos)
        for route in options.routes
    ]
    routed = time.perf_counter()

    # One batched weather call for every checkpoint of every route; the service dedupes cells.
    samples = get_samples([(cp.lat, cp.lon, cp.eta) for route_cps in checkpoints for cp in route_cps])
    weathered = time.perf_counter()

    wind_metric = settings.RISK_WIND_METRIC
    evaluated: list[EvaluatedRoute] = []
    offset = 0
    for route, route_cps in zip(options.routes, checkpoints):
        route_samples = samples[offset : offset + len(route_cps)]
        offset += len(route_cps)
        risks = [classify_checkpoint(s, request.load_lb, wind_metric) for s in route_samples]
        summary = summarize_route([(cp.distance_from_start_miles, r) for cp, r in zip(route_cps, risks)])
        evaluated.append(EvaluatedRoute(route, route_cps, route_samples, risks, summary))

    # Travel time for ranking is door to door: HOS breaks included when applied.
    ranking = rank_routes([RouteOption(e.route.id, e.summary, e.elapsed_seconds) for e in evaluated])
    by_id = {e.route.id: e for e in evaluated}
    ranked = [by_id[option.route_id] for option in ranking.ranked]

    routes_json = [
        route_json(e, rank=i + 1, is_recommended=e.route.id == ranking.recommended_id)
        for i, e in enumerate(ranked)
    ]
    corridor = [
        [[round(lon, 3), round(lat, 3)] for lon, lat in resample(e.route.geometry, CORRIDOR_SPACING_KM)]
        for e in ranked
    ]
    finished = time.perf_counter()

    return {
        "request": {
            "origin": place_json(origin),
            "destination": place_json(destination),
            "depart_at": iso(request.depart_at),
            "load_lb": request.load_lb,
            "interval_miles": request.interval_miles,
            "apply_hos": request.apply_hos,
        },
        "recommended_route_id": ranking.recommended_id,
        "recommendation_reason": ranking.explanation,
        "travel_advised": ranking.travel_advised,
        "warning": ranking.warning,
        "fewer_than_three": options.fewer_than_three,
        "fewer_than_three_reason": options.reason,
        "routes": routes_json,
        "corridor": corridor,
        "meta": {
            "generated_at": iso(datetime.now(UTC)),
            "wind_metric": wind_metric,
            "hos_applied": request.apply_hos,
            "level_labels": LEVEL_LABELS,
            "timing_ms": {
                "routing": round((routed - started) * 1000),
                "weather": round((weathered - routed) * 1000),
                "total": round((finished - started) * 1000),
            },
        },
    }


def resolve_place(place: PlaceInput, role: str) -> ResolvedPlace:
    """Coordinates pass through; a text query is geocoded and its first result taken."""
    if place.query is not None:
        try:
            found = geocoding.find_place(place.query)
        except LocationNotFound:
            raise LocationNotFound(f"{role} not found: no place matches {place.query!r}.") from None
        return ResolvedPlace(found.full_address or found.name, found.lat, found.lon)
    if place.lat is None or place.lon is None:
        raise ValueError(f"{role} needs lat and lon, or a query")
    name = (place.name or "").strip() or f"{place.lat:.4f}, {place.lon:.4f}"
    return ResolvedPlace(name, place.lat, place.lon)


# --- JSON shaping ------------------------------------------------------------------


def route_json(e: EvaluatedRoute, rank: int, is_recommended: bool) -> dict[str, Any]:
    route, last = e.route, e.checkpoints[-1]
    kept = simplify_indices(route.geometry, SIMPLIFY_TOLERANCE_DEG)
    return {
        "id": route.id,
        "label": route.label,
        "source": route.source,
        "rank": rank,
        "is_recommended": is_recommended,
        "distance_miles": round(route.distance_miles, 1),
        "drive_seconds": round(last.drive_seconds),
        "elapsed_seconds": round(last.elapsed_seconds),
        "arrive_at": iso(last.eta),
        "summary": summary_json(e.summary),
        "geometry": [coord(route.geometry[i]) for i in kept],
        "risk_segments": risk_segments(route, e.checkpoints, e.risks, kept),
        "checkpoints": [checkpoint_json(cp, s, r) for cp, s, r in zip(e.checkpoints, e.samples, e.risks)],
    }


def summary_json(summary: RouteRiskSummary) -> dict[str, Any]:
    return {
        "miles_by_level": [round(summary.miles_by_level[level], 2) for level in RiskLevel],
        "severe_miles": round(summary.severe_miles, 2),
        "high_miles": round(summary.high_miles, 2),
        "avg_risk": round(summary.avg_risk, 2),
        "max_level": int(summary.max_level),
        "has_no_travel": summary.has_no_travel,
    }


def checkpoint_json(cp: Checkpoint, sample: WeatherSample, risk: CheckpointRisk) -> dict[str, Any]:
    return {
        "index": cp.index,
        "miles": round(cp.distance_from_start_miles, 2),
        "lat": round(cp.lat, 5),
        "lon": round(cp.lon, 5),
        "eta": iso(cp.eta),
        "drive_seconds": round(cp.drive_seconds),
        "elapsed_seconds": round(cp.elapsed_seconds),
        "weather": {
            "wind_mph": round(sample.wind_speed_mph, 1),
            "gust_mph": round(sample.wind_gust_mph, 1),
            "rain_in_hr": round(sample.rain_in_hr, 3),
            "snow_in_hr": round(sample.snow_in_hr, 3),
        },
        "risk": {
            "level": int(risk.level),
            "label": risk.level.label,
            "wind_level": int(risk.wind_level),
            "rain_level": int(risk.rain_level),
            "snow_level": int(risk.snow_level),
            "drivers": list(risk.drivers),
            "reasons": list(risk.reasons),
        },
    }


def risk_segments(
    route: Route, checkpoints: Sequence[Checkpoint], risks: Sequence[CheckpointRisk], kept: Sequence[int]
) -> list[dict[str, Any]]:
    """The simplified geometry split at the checkpoints, one piece per consecutive pair.

    A piece takes the worse of its two end checkpoints' levels, the rule summarize_route uses,
    so the map colours agree with the mileage numbers. Each piece runs from one checkpoint's
    exact position, through the kept route points between them, to the next checkpoint.
    """
    vertex_miles = [0.0]
    for meters in route.segment_distances_m:
        vertex_miles.append(vertex_miles[-1] + meters / METERS_PER_MILE)

    pieces = []
    j = 0  # next kept vertex not yet used
    for (a, risk_a), (b, risk_b) in zip(zip(checkpoints, risks), zip(checkpoints[1:], risks[1:])):
        while j < len(kept) and vertex_miles[kept[j]] <= a.distance_from_start_miles + SAME_POINT_MILES:
            j += 1
        coordinates = [coord((a.lon, a.lat))]
        while j < len(kept) and vertex_miles[kept[j]] < b.distance_from_start_miles - SAME_POINT_MILES:
            coordinates.append(coord(route.geometry[kept[j]]))
            j += 1
        coordinates.append(coord((b.lon, b.lat)))
        pieces.append(
            {
                "start_mi": round(a.distance_from_start_miles, 2),
                "end_mi": round(b.distance_from_start_miles, 2),
                "level": int(max(risk_a.level, risk_b.level)),
                "coordinates": coordinates,
            }
        )
    return pieces


def place_json(place: ResolvedPlace) -> dict[str, Any]:
    return {"name": place.name, "lat": round(place.lat, 5), "lon": round(place.lon, 5)}


def coord(point: LonLat) -> list[float]:
    return [round(point[0], 5), round(point[1], 5)]


def iso(moment: datetime) -> str:
    """UTC ISO 8601 to the second, with a Z suffix."""
    return moment.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
