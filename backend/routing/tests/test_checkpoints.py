from datetime import UTC, datetime, timedelta, timezone

import pytest

from routing.services.checkpoints import METERS_PER_MILE, build_checkpoints
from routing.services.directions import Route

DEPART = datetime(2026, 12, 19, 6, 0, tzinfo=UTC)


def make_route(segments: list[tuple[float, float]], geometry: list[tuple[float, float]] | None = None) -> Route:
    """A route from (miles, seconds) segments; by default the points run east along the equator."""
    if geometry is None:
        geometry = [(i * 0.1, 0.0) for i in range(len(segments) + 1)]
    distances = [miles * METERS_PER_MILE for miles, _ in segments]
    durations = [seconds for _, seconds in segments]
    return Route(
        id="A",
        label="Test",
        source="mapbox",
        distance_miles=sum(miles for miles, _ in segments),
        duration_seconds=sum(durations),
        geometry=geometry,
        segment_distances_m=distances,
        segment_durations_s=durations,
    )


# --- Count and spacing ---------------------------------------------------------


@pytest.mark.parametrize(
    ("interval", "expected_miles"),
    [
        (10, [0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100]),
        (25, [0, 25, 50, 75, 100]),
        (50, [0, 50, 100]),
    ],
)
def test_count_and_spacing_when_the_route_is_a_multiple(interval: int, expected_miles: list[int]) -> None:
    route = make_route([(10, 600)] * 10)  # 100 miles
    checkpoints = build_checkpoints(route, interval, DEPART, apply_hos=False)
    assert [c.distance_from_start_miles for c in checkpoints] == pytest.approx(expected_miles)
    assert [c.index for c in checkpoints] == list(range(len(expected_miles)))


@pytest.mark.parametrize(
    ("interval", "expected_miles"),
    [
        (10, [0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 103]),
        (25, [0, 25, 50, 75, 100, 103]),
        (50, [0, 50, 100, 103]),
    ],
)
def test_destination_is_always_the_last_checkpoint(interval: int, expected_miles: list[float]) -> None:
    route = make_route([(10, 600)] * 10 + [(3, 180)])  # 103 miles
    checkpoints = build_checkpoints(route, interval, DEPART, apply_hos=False)
    assert [c.distance_from_start_miles for c in checkpoints] == pytest.approx(expected_miles)
    last = checkpoints[-1]
    assert (last.lon, last.lat) == route.geometry[-1]
    assert last.drive_seconds == pytest.approx(route.duration_seconds)


def test_route_shorter_than_the_interval_has_origin_and_destination() -> None:
    checkpoints = build_checkpoints(make_route([(7, 500)]), 50, DEPART, apply_hos=False)
    assert [c.distance_from_start_miles for c in checkpoints] == pytest.approx([0, 7])


def test_zero_length_route_has_one_checkpoint() -> None:
    route = make_route([(0, 0)], geometry=[(5.0, 5.0), (5.0, 5.0)])
    checkpoints = build_checkpoints(route, 10, DEPART, apply_hos=False)
    assert len(checkpoints) == 1
    assert checkpoints[0].eta == DEPART


# --- Interpolation -------------------------------------------------------------


def test_position_and_time_are_interpolated_within_the_segment() -> None:
    # Segment 1: (0, 0) -> (1, 0), 20 mi in 1200 s. Segment 2: (1, 0) -> (1, 2), 30 mi in 3000 s.
    route = make_route([(20, 1200), (30, 3000)], geometry=[(0.0, 0.0), (1.0, 0.0), (1.0, 2.0)])
    by_mile = {round(c.distance_from_start_miles): c for c in build_checkpoints(route, 10, DEPART, False)}

    ten = by_mile[10]  # halfway along segment 1
    assert (ten.lon, ten.lat) == pytest.approx((0.5, 0.0))
    assert ten.drive_seconds == pytest.approx(600)

    thirty = by_mile[30]  # 10 of 30 miles into segment 2
    assert (thirty.lon, thirty.lat) == pytest.approx((1.0, 2 * 10 / 30))
    assert thirty.drive_seconds == pytest.approx(1200 + 3000 * 10 / 30)

    [_, twenty_five, _] = build_checkpoints(route, 25, DEPART, False)  # 5 of 30 miles into segment 2
    assert (twenty_five.lon, twenty_five.lat) == pytest.approx((1.0, 2 * 5 / 30))
    assert twenty_five.drive_seconds == pytest.approx(1200 + 3000 * 5 / 30)

    end = by_mile[50]
    assert (end.lon, end.lat) == (1.0, 2.0)
    assert end.drive_seconds == pytest.approx(4200)


def test_zero_length_segments_are_skipped() -> None:
    route = make_route([(0, 0), (20, 1200)], geometry=[(0.0, 0.0), (0.0, 0.0), (1.0, 0.0)])
    checkpoints = build_checkpoints(route, 10, DEPART, apply_hos=False)
    assert [c.lon for c in checkpoints] == pytest.approx([0, 0.5, 1])
    assert [c.drive_seconds for c in checkpoints] == pytest.approx([0, 600, 1200])


# --- ETA -----------------------------------------------------------------------


def test_eta_without_hos_is_departure_plus_drive_time() -> None:
    route = make_route([(10, 600)] * 10)
    for c in build_checkpoints(route, 25, DEPART, apply_hos=False):
        assert c.elapsed_seconds == c.drive_seconds
        assert c.eta == DEPART + timedelta(seconds=c.drive_seconds)


def test_eta_with_hos_includes_breaks() -> None:
    route = make_route([(50, 3600)] * 12)  # 600 mi, 12 h of driving
    checkpoints = build_checkpoints(route, 50, DEPART, apply_hos=True)
    by_mile = {round(c.distance_from_start_miles): c for c in checkpoints}
    assert by_mile[400].elapsed_seconds == pytest.approx(8 * 3600)  # break not needed yet
    assert by_mile[450].elapsed_seconds == pytest.approx(9.5 * 3600)  # 30-minute break after 8 h
    assert by_mile[600].elapsed_seconds == pytest.approx((12 + 0.5 + 10) * 3600)  # 10 h reset after 11 h
    assert by_mile[600].eta == DEPART + timedelta(hours=22.5)


def test_eta_is_utc_whatever_the_departure_zone() -> None:
    chicago = timezone(timedelta(hours=-6))
    depart = datetime(2026, 12, 19, 0, 0, tzinfo=chicago)  # 06:00 UTC
    checkpoints = build_checkpoints(make_route([(10, 600)]), 10, depart, apply_hos=False)
    assert checkpoints[0].eta == DEPART
    assert checkpoints[0].eta.utcoffset() == timedelta(0)


# --- Validation ----------------------------------------------------------------


@pytest.mark.parametrize("interval", [0, 5, 20, 100])
def test_only_10_25_or_50_mile_intervals(interval: int) -> None:
    with pytest.raises(ValueError, match="interval_miles"):
        build_checkpoints(make_route([(10, 600)]), interval, DEPART, apply_hos=False)


def test_naive_departure_is_rejected() -> None:
    with pytest.raises(ValueError, match="timezone"):
        build_checkpoints(make_route([(10, 600)]), 10, datetime(2026, 12, 19, 6), apply_hos=False)


def test_mismatched_segment_arrays_are_rejected() -> None:
    route = make_route([(10, 600), (10, 600)])
    broken = Route(**{**route.__dict__, "segment_durations_s": [600.0]})
    with pytest.raises(ValueError, match="segment"):
        build_checkpoints(broken, 10, DEPART, apply_hos=False)
