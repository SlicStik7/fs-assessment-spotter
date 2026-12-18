"""Geometry helpers on (longitude, latitude) pairs, the order GeoJSON and Mapbox use.

Pure Python with no Django imports. Distances are great-circle kilometres.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import pairwise

LonLat = tuple[float, float]

EARTH_RADIUS_KM = 6371.0088
KM_PER_MILE = 1.609344
KM_PER_DEG_LAT = 110.574
KM_PER_DEG_LON_AT_EQUATOR = 111.320


@dataclass(frozen=True)
class LatLon:
    """A named point, so callers never mix up the coordinate order."""

    lat: float
    lon: float

    def __post_init__(self) -> None:
        if not (-90 <= self.lat <= 90 and -180 <= self.lon <= 180):
            raise ValueError(f"Invalid coordinates: lat={self.lat}, lon={self.lon}")

    @property
    def lonlat(self) -> LonLat:
        return (self.lon, self.lat)


def distance_km(a: LonLat, b: LonLat) -> float:
    """Great-circle (haversine) distance between two points."""
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(min(1.0, h)))


def path_length_km(path: Sequence[LonLat]) -> float:
    return sum(distance_km(a, b) for a, b in pairwise(path))


def _lerp(a: LonLat, b: LonLat, t: float) -> LonLat:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def point_along(path: Sequence[LonLat], fraction: float) -> LonLat:
    """The point at `fraction` (0–1) of the path's length."""
    if not path:
        raise ValueError("Empty path")
    target = path_length_km(path) * min(max(fraction, 0.0), 1.0)
    travelled = 0.0
    for a, b in pairwise(path):
        segment = distance_km(a, b)
        if segment > 0 and travelled + segment >= target:
            return _lerp(a, b, (target - travelled) / segment)
        travelled += segment
    return path[-1]


def resample(path: Sequence[LonLat], spacing_km: float) -> list[LonLat]:
    """Points every `spacing_km` along the path, always including both ends."""
    if spacing_km <= 0:
        raise ValueError("spacing_km must be positive")
    if not path:
        return []
    points = [path[0]]
    since_last = 0.0  # distance travelled since the last emitted point
    for a, b in pairwise(path):
        segment = distance_km(a, b)
        if segment == 0:
            continue
        position = spacing_km - since_last
        while position <= segment:
            points.append(_lerp(a, b, position / segment))
            position += spacing_km
        since_last = segment - (position - spacing_km)
    if points[-1] != path[-1]:
        points.append(path[-1])
    return points


def offset_perpendicular(
    point: LonLat, start: LonLat, end: LonLat, distance: float, side: int
) -> LonLat:
    """Move `point` `distance` km at a right angle to the start→end line.

    side=+1 moves left of the direction of travel, side=-1 right. Uses a local flat
    approximation, which is accurate enough for placing a via point.
    """
    mean_lat = math.radians((start[1] + end[1]) / 2)
    dx = (end[0] - start[0]) * KM_PER_DEG_LON_AT_EQUATOR * math.cos(mean_lat)
    dy = (end[1] - start[1]) * KM_PER_DEG_LAT
    norm = math.hypot(dx, dy)
    if norm == 0:
        raise ValueError("start and end are the same point")
    perp_x, perp_y = -dy / norm, dx / norm
    km_per_deg_lon = KM_PER_DEG_LON_AT_EQUATOR * math.cos(math.radians(point[1]))
    return (
        point[0] + side * perp_x * distance / km_per_deg_lon,
        point[1] + side * perp_y * distance / KM_PER_DEG_LAT,
    )


class _PointGrid:
    """Grid index of points for fast 'is anything within r km' lookups.

    Cells are at least r km wide everywhere in the data, so any point within r km of a
    query lies in the query's cell or one of its 8 neighbours.
    """

    def __init__(self, points: Iterable[LonLat], radius_km: float) -> None:
        points = list(points)
        self.radius_km = radius_km
        max_abs_lat = min(max((abs(p[1]) for p in points), default=0.0), 89.0)
        self.cell_lat = radius_km / KM_PER_DEG_LAT
        self.cell_lon = radius_km / (KM_PER_DEG_LON_AT_EQUATOR * math.cos(math.radians(max_abs_lat)))
        self.cells: dict[tuple[int, int], list[LonLat]] = {}
        for p in points:
            self.cells.setdefault(self._cell(p), []).append(p)

    def _cell(self, p: LonLat) -> tuple[int, int]:
        return (math.floor(p[0] / self.cell_lon), math.floor(p[1] / self.cell_lat))

    def has_point_within(self, p: LonLat) -> bool:
        cx, cy = self._cell(p)
        return any(
            distance_km(p, q) <= self.radius_km
            for dx in (-1, 0, 1)
            for dy in (-1, 0, 1)
            for q in self.cells.get((cx + dx, cy + dy), ())
        )


def fraction_near(
    path: Sequence[LonLat],
    others: Sequence[Sequence[LonLat]],
    radius_km: float,
    max_samples: int = 200,
) -> float:
    """Share of `path`'s length lying within `radius_km` of any of `others`.

    Samples the path at up to `max_samples` evenly spaced points, and densifies the other
    paths to radius/4 spacing, so the cost stays linear in route length.
    """
    if not path or not others:
        return 0.0
    length = path_length_km(path)
    if length == 0:
        samples = [path[0]]
    else:
        samples = resample(path, max(length / max_samples, radius_km / 4))
    grid = _PointGrid(
        (p for other in others for p in resample(other, radius_km / 4)), radius_km
    )
    return sum(grid.has_point_within(s) for s in samples) / len(samples)


def simplify_indices(path: Sequence[LonLat], tolerance_deg: float) -> list[int]:
    """Ramer-Douglas-Peucker: indices of the points to keep, always both ends.

    Distances are planar, in degrees, to the segment between the kept neighbours. Iterative,
    so routes with tens of thousands of points never hit the recursion limit.
    """
    if tolerance_deg < 0:
        raise ValueError("tolerance_deg must be >= 0")
    n = len(path)
    if n <= 2:
        return list(range(n))
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        first, last = stack.pop()
        farthest, farthest_distance = -1, tolerance_deg
        for i in range(first + 1, last):
            d = _segment_distance(path[i], path[first], path[last])
            if d > farthest_distance:
                farthest, farthest_distance = i, d
        if farthest != -1:
            keep[farthest] = True
            stack.append((first, farthest))
            stack.append((farthest, last))
    return [i for i, kept in enumerate(keep) if kept]


def simplify(path: Sequence[LonLat], tolerance_deg: float) -> list[LonLat]:
    """The path with Ramer-Douglas-Peucker simplification applied."""
    return [path[i] for i in simplify_indices(path, tolerance_deg)]


def _segment_distance(p: LonLat, a: LonLat, b: LonLat) -> float:
    """Planar distance from p to the segment a-b, in degrees."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length_sq))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))
