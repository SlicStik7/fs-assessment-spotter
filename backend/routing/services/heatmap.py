"""Corridor weather heatmap: a lattice of points near the routes, scored hourly for 0-48 h.

Stateless: the request carries the corridor from the plan response, so any server worker
can answer it. Lattice points sit on fixed multiples of the spacing, so repeated requests
hit the same weather cells and therefore the weather cache.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from django.conf import settings

from .geo import KM_PER_DEG_LAT, KM_PER_DEG_LON_AT_EQUATOR, LonLat, distance_km
from .risk import risk_score
from .weather import HOUR_SECONDS, cell_of, get_hourly_series

RADIUS_KM = 60.0
MAX_POINTS = 250  # Open-Meteo counts every location toward the free daily limit
# Spacings tried in order until the grid fits MAX_POINTS. Fixed values keep the lattice stable.
SPACINGS_DEG = (0.25, 0.3, 0.4, 0.5, 0.6, 0.75, 1.0, 1.25, 1.5, 2.0)
FORECAST_HOURS = 48  # hours 0-48 inclusive: 49 entries


class CorridorTooLarge(ValueError):
    """Even the widest spacing gives more than MAX_POINTS points."""


def build_heatmap(corridor: Sequence[Sequence[LonLat]], depart_at: datetime, load_lb: float) -> dict[str, Any]:
    """Hourly scores (0.0-4.0) and levels for every lattice point near the corridor."""
    points, spacing = corridor_grid([p for line in corridor for p in line])
    first_hour = floor_hour(depart_at)
    hours = [first_hour + h * HOUR_SECONDS for h in range(FORECAST_HOURS + 1)]

    series = get_hourly_series(
        [(lat, lon) for lon, lat in points], datetime.fromtimestamp(first_hour, UTC), len(hours)
    )
    wind_metric = settings.RISK_WIND_METRIC
    scores: list[list[float]] = []
    levels: list[list[int]] = []
    for lon, lat in points:
        point_scores, point_levels = [], []
        for sample in series[cell_of(lat, lon)]:
            score, level = risk_score(sample, load_lb, wind_metric)
            point_scores.append(round(score, 2))
            point_levels.append(int(level))
        scores.append(point_scores)
        levels.append(point_levels)

    return {
        "hours": hours,
        "points": [[lon, lat] for lon, lat in points],
        "scores": scores,
        "levels": levels,
        "spacing_deg": spacing,
    }


def corridor_grid(
    corridor: Sequence[LonLat], radius_km: float = RADIUS_KM, max_points: int = MAX_POINTS
) -> tuple[list[LonLat], float]:
    """Lattice points within radius_km of any corridor point, at the finest spacing that fits."""
    if not corridor:
        raise ValueError("The corridor needs at least one point")
    for spacing in SPACINGS_DEG:
        points = lattice_near(corridor, spacing, radius_km, limit=max_points)
        if points is not None:
            return points, spacing
    raise CorridorTooLarge(
        f"The corridor is too large for the heatmap (over {max_points} points at {SPACINGS_DEG[-1]}° spacing)."
    )


def lattice_near(
    corridor: Sequence[LonLat], spacing: float, radius_km: float, limit: int
) -> list[LonLat] | None:
    """Points (lon, lat) on multiples of spacing within radius_km of a corridor point, sorted
    by latitude then longitude; None as soon as there are more than limit."""
    found: set[tuple[int, int]] = set()
    dlat = radius_km / KM_PER_DEG_LAT
    for lon, lat in corridor:
        # Longitude degrees shrink towards the poles: size the box for its poleward edge.
        poleward = min(abs(lat) + dlat, 89.0)
        dlon = radius_km / (KM_PER_DEG_LON_AT_EQUATOR * math.cos(math.radians(poleward)))
        for i in range(math.ceil((lat - dlat) / spacing), math.floor((lat + dlat) / spacing) + 1):
            for j in range(math.ceil((lon - dlon) / spacing), math.floor((lon + dlon) / spacing) + 1):
                if (i, j) in found:
                    continue
                if distance_km((lon, lat), (j * spacing, i * spacing)) <= radius_km:
                    found.add((i, j))
                    if len(found) > limit:
                        return None
    return [(_snap(j * spacing), _snap(i * spacing)) for i, j in sorted(found)]


def floor_hour(moment: datetime) -> int:
    """Unix seconds of the whole hour at or before moment."""
    if moment.tzinfo is None:
        raise ValueError("moment must be timezone-aware")
    return math.floor(moment.timestamp() / HOUR_SECONDS) * HOUR_SECONDS


def _snap(value: float) -> float:
    return round(value, 4) + 0.0  # tidy float noise (0.3 * 137 = 41.099999...) and -0.0
