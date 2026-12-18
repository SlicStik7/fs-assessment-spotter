import pytest

from routing.services.geo import (
    LatLon,
    distance_km,
    fraction_near,
    offset_perpendicular,
    path_length_km,
    point_along,
    _segment_distance,
    resample,
    simplify,
    simplify_indices,
)

CHICAGO = (-87.63, 41.88)
DENVER = (-104.99, 39.74)


def test_distance_known_value() -> None:
    # Chicago–Denver great-circle distance is about 1,480 km.
    assert distance_km(CHICAGO, DENVER) == pytest.approx(1480, rel=0.01)


def test_point_along_halfway() -> None:
    path = [(0.0, 0.0), (1.0, 0.0), (2.0, 0.0)]
    assert point_along(path, 0.5) == pytest.approx((1.0, 0.0))
    assert point_along(path, 0) == (0.0, 0.0)
    assert point_along(path, 1) == (2.0, 0.0)


def test_resample_spacing_and_ends() -> None:
    path = [(0.0, 0.0), (1.0, 0.0)]  # about 111 km
    points = resample(path, 10)
    assert points[0] == path[0] and points[-1] == path[-1]
    gaps = [distance_km(a, b) for a, b in zip(points, points[1:])]
    assert all(gap == pytest.approx(10, abs=0.01) for gap in gaps[:-1])
    assert sum(gaps) == pytest.approx(path_length_km(path))


def test_offset_is_perpendicular_and_sized() -> None:
    mid = point_along([CHICAGO, DENVER], 0.5)
    left = offset_perpendicular(mid, CHICAGO, DENVER, 100, side=1)
    right = offset_perpendicular(mid, CHICAGO, DENVER, 100, side=-1)
    assert distance_km(mid, left) == pytest.approx(100, rel=0.02)
    assert distance_km(mid, right) == pytest.approx(100, rel=0.02)
    # Facing west, left is south.
    assert left[1] < mid[1] < right[1]
    # Both stay roughly equidistant from the two ends (perpendicular, not along the line).
    assert distance_km(left, CHICAGO) == pytest.approx(distance_km(left, DENVER), rel=0.03)


def test_fraction_near_identical_and_far() -> None:
    line = [CHICAGO, DENVER]
    assert fraction_near(line, [line], 2.0) == 1.0
    shifted = [(lon, lat + 0.5) for lon, lat in line]  # about 55 km north
    assert fraction_near(shifted, [line], 2.0) == 0.0


def test_fraction_near_partial_overlap() -> None:
    base = [(-100.0, 40.0), (-98.0, 40.0)]
    # About 85 km on the base line, then 50 km north, then 85 km parallel 50 km away.
    candidate = [(-100.0, 40.0), (-99.0, 40.0), (-99.0, 40.45), (-98.0, 40.45)]
    share = fraction_near(candidate, [base], 2.0)
    near_km = distance_km(candidate[0], candidate[1]) + 2.0  # plus the first 2 km north
    assert share == pytest.approx(near_km / path_length_km(candidate), abs=0.02)


def test_latlon_validates() -> None:
    with pytest.raises(ValueError):
        LatLon(lat=91, lon=0)
    assert LatLon(lat=41.88, lon=-87.63).lonlat == (-87.63, 41.88)


# --- Ramer-Douglas-Peucker -----------------------------------------------------------


def test_simplify_straight_line_keeps_only_the_ends() -> None:
    path = [(-100.0 + i * 0.01, 40.0) for i in range(101)]
    assert simplify(path, 0.0005) == [path[0], path[-1]]


def test_simplify_keeps_both_ends_and_reduces_points() -> None:
    import math

    # A gentle curve with 0.0001° of noise: far fewer points, same ends, never off by more
    # than the tolerance.
    path = [
        (-100.0 + i * 0.001, 40.0 + 0.2 * math.sin(i / 300) + (0.0001 if i % 3 == 0 else 0.0))
        for i in range(2000)
    ]
    kept = simplify_indices(path, 0.0005)
    assert kept[0] == 0 and kept[-1] == len(path) - 1
    assert kept == sorted(set(kept))
    assert len(kept) < len(path) / 10
    simplified = [path[i] for i in kept]
    for i, point in enumerate(path):  # every dropped point lies within tolerance of the result
        assert min(_segment_distance(point, a, b) for a, b in zip(simplified, simplified[1:])) <= 0.0005 + 1e-12


def test_simplify_keeps_corners_above_the_tolerance() -> None:
    path = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (2.0, 1.0)]
    assert simplify(path, 0.0005) == path
    assert simplify([(0.0, 0.0), (1.0, 0.0004), (2.0, 0.0)], 0.0005) == [(0.0, 0.0), (2.0, 0.0)]


@pytest.mark.parametrize("n", [0, 1, 2])
def test_simplify_short_paths(n: int) -> None:
    path = [(float(i), 0.0) for i in range(n)]
    assert simplify(path, 0.0005) == path


def test_simplify_deep_split_does_not_hit_the_recursion_limit() -> None:
    # A zigzag keeps every point and splits one point at a time: 1,500 levels deep, past
    # Python's default recursion limit of 1,000. The iterative version doesn't care.
    path = [(i * 0.001, 0.001 * (i % 2)) for i in range(1_500)]
    assert len(simplify_indices(path, 0.0005)) == 1_500


def test_simplify_rejects_negative_tolerance() -> None:
    with pytest.raises(ValueError):
        simplify([(0.0, 0.0)], -1)
