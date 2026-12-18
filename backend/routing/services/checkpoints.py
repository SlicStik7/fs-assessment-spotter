"""Checkpoints along a route: position, drive time and ETA every N miles.

Pure functions, no HTTP. Distances and times come from the Mapbox per-segment
annotations, so a checkpoint's drive time matches Mapbox's own duration estimate.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import accumulate

from .directions import Route
from .geo import KM_PER_MILE
from .hos import drive_to_elapsed

VALID_INTERVALS_MILES = (10, 25, 50)
METERS_PER_MILE = KM_PER_MILE * 1000
# A regular mark this close to the destination is the destination: no duplicate checkpoint.
END_TOLERANCE_MILES = 1e-6


@dataclass(frozen=True)
class Checkpoint:
    index: int
    distance_from_start_miles: float
    lat: float
    lon: float
    drive_seconds: float  # pure driving time from the origin
    elapsed_seconds: float  # clock time from departure (HOS breaks included when applied)
    eta: datetime  # UTC


def build_checkpoints(
    route: Route, interval_miles: int, depart_at: datetime, apply_hos: bool
) -> list[Checkpoint]:
    """Checkpoints at mile 0, every interval_miles, and at the destination."""
    if interval_miles not in VALID_INTERVALS_MILES:
        raise ValueError(f"interval_miles must be one of {VALID_INTERVALS_MILES}, got {interval_miles!r}")
    if depart_at.tzinfo is None:
        raise ValueError("depart_at must be timezone-aware")
    geometry, distances, durations = route.geometry, route.segment_distances_m, route.segment_durations_s
    if len(geometry) < 2 or len(distances) != len(geometry) - 1 or len(durations) != len(distances):
        raise ValueError(
            "A route needs at least 2 points and one distance and duration per segment "
            f"(got {len(geometry)} points, {len(distances)} distances, {len(durations)} durations)"
        )

    cum_m = [0.0, *accumulate(distances)]
    cum_s = [0.0, *accumulate(durations)]
    total_miles = cum_m[-1] / METERS_PER_MILE

    marks = [k * interval_miles for k in range(math.ceil(total_miles / interval_miles) + 1)]
    marks = [m for m in marks if m < total_miles - END_TOLERANCE_MILES]
    marks.append(total_miles)

    depart_utc = depart_at.astimezone(UTC)
    checkpoints = []
    for index, miles in enumerate(marks):
        lon, lat, drive = _locate(miles * METERS_PER_MILE, geometry, cum_m, cum_s)
        elapsed = drive_to_elapsed(drive) if apply_hos else drive
        checkpoints.append(
            Checkpoint(
                index=index,
                distance_from_start_miles=miles,
                lat=lat,
                lon=lon,
                drive_seconds=drive,
                elapsed_seconds=elapsed,
                eta=depart_utc + timedelta(seconds=elapsed),
            )
        )
    return checkpoints


def _locate(
    meters: float, geometry: list[tuple[float, float]], cum_m: list[float], cum_s: list[float]
) -> tuple[float, float, float]:
    """(lon, lat, drive_seconds) at a distance along the route, linear within the segment."""
    if meters >= cum_m[-1]:
        lon, lat = geometry[-1]
        return lon, lat, cum_s[-1]
    # Segment i spans cum_m[i] .. cum_m[i + 1]; bisect_right skips zero-length segments.
    i = min(bisect_right(cum_m, meters) - 1, len(geometry) - 2)
    length = cum_m[i + 1] - cum_m[i]
    t = (meters - cum_m[i]) / length if length > 0 else 0.0
    (lon_a, lat_a), (lon_b, lat_b) = geometry[i], geometry[i + 1]
    return (
        lon_a + (lon_b - lon_a) * t,
        lat_a + (lat_b - lat_a) * t,
        cum_s[i] + (cum_s[i + 1] - cum_s[i]) * t,
    )
