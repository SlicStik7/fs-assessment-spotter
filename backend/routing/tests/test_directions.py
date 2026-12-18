import json
import re
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
import requests
import responses

from routing.services import mapbox
from routing.services.directions import (
    gross_weight_tons,
    get_route_options,
    parse_route,
    route_label,
    via_points,
)
from routing.services.geo import LatLon, LonLat, distance_km, point_along

DIRECTIONS_URL = re.compile(r"https://api\.mapbox\.com/directions/v5/mapbox/driving/.*")

ORIGIN = LatLon(lat=41.88, lon=-87.63)  # Chicago
DESTINATION = LatLon(lat=39.74, lon=-104.99)  # Denver
STRAIGHT: list[LonLat] = [ORIGIN.lonlat, (-93.0, 41.3), (-99.0, 40.6), DESTINATION.lonlat]
NORTH: list[LonLat] = [ORIGIN.lonlat, (-94.0, 43.6), (-100.0, 42.8), DESTINATION.lonlat]
SOUTH: list[LonLat] = [ORIGIN.lonlat, (-94.0, 38.9), (-100.0, 38.4), DESTINATION.lonlat]
DEPART = datetime.now(UTC) + timedelta(hours=2)


# --- Handcrafted Mapbox fixtures ----------------------------------------------


def mapbox_route(coords: list[LonLat], duration: float, summary: str) -> dict[str, Any]:
    """A Mapbox route object with consistent geometry and per-segment annotations."""
    distances = [distance_km(a, b) * 1000 for a, b in pairwise(coords)]
    total = sum(distances)
    return {
        "distance": total,
        "duration": duration,
        "geometry": {"type": "LineString", "coordinates": [list(c) for c in coords]},
        "legs": [
            {
                "summary": summary,
                "distance": total,
                "duration": duration,
                "annotation": {
                    "distance": distances,
                    "duration": [duration * d / total for d in distances],
                },
            }
        ],
    }


def ok(*routes: dict[str, Any]) -> dict[str, Any]:
    return {"code": "Ok", "routes": list(routes), "waypoints": []}


def points_in(request) -> list[LonLat]:
    # urlsplit, not urlparse: urlparse would cut the path at the first ";".
    path = unquote(urlsplit(request.url).path).rsplit("/", 1)[-1]
    return [tuple(map(float, pair.split(","))) for pair in path.split(";")]  # type: ignore[misc]


def params_of(request) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(request.url).query).items()}


def expected_vias(primary: list[LonLat] = STRAIGHT) -> list[LonLat]:
    """The via candidates in judging order: 12% left, 12% right, 25% left, 25% right."""
    straight_km = distance_km(ORIGIN.lonlat, DESTINATION.lonlat)
    return via_points(point_along(primary, 0.5), ORIGIN.lonlat, DESTINATION.lonlat, straight_km)


def same_point(a: LonLat, b: LonLat) -> bool:
    return abs(a[0] - b[0]) < 1e-5 and abs(a[1] - b[1]) < 1e-5


def through_via(request) -> dict[str, Any]:
    """A detour that really passes through the requested via point."""
    origin, via, destination = points_in(request)
    return ok(mapbox_route([origin, via, destination], 70_000, "Via Road"))


def directions_mock(
    mocked: responses.RequestsMock, primary: dict[str, Any], via_handler=through_via
) -> None:
    """Primary (2-point) requests get `primary`; via (3-point) requests go to `via_handler`."""

    def callback(request):
        body = primary if len(points_in(request)) == 2 else via_handler(request)
        return (200, {}, json.dumps(body))

    mocked.add_callback(responses.GET, DIRECTIONS_URL, callback=callback)


def via_requests(mocked: responses.RequestsMock) -> list:
    return [c.request for c in mocked.calls if len(points_in(c.request)) == 3]


# --- Parsing ------------------------------------------------------------------


def test_parse_route() -> None:
    raw = mapbox_route(STRAIGHT, 54_000, "I 80, I 76 West")  # as Mapbox writes it
    route = parse_route(raw, "mapbox")
    assert route.label == "I-80, I-76"
    assert route.source == "mapbox"
    assert route.distance_miles == pytest.approx(raw["distance"] / 1609.344)
    assert route.duration_seconds == 54_000
    assert route.geometry == STRAIGHT
    assert len(route.segment_distances_m) == len(route.segment_durations_s) == len(STRAIGHT) - 1
    assert sum(route.segment_durations_s) == pytest.approx(54_000)


def test_route_label_merges_legs_without_duplicates() -> None:
    legs = [{"summary": "I 80, I 76"}, {"summary": "I 76, US 6"}, {"summary": ""}]
    assert route_label(legs) == "I-80, I-76, US 6"


@pytest.mark.parametrize(
    ("summary", "label"),
    [
        ("I 20 East, I 20", "I-20"),  # live Dallas -> Atlanta summary
        ("I 55 South, I 80", "I-55, I-80"),
        ("I 30 East, I 22 East", "I-30, I-22"),
        ("US 36, I 70", "US 36, I-70"),
        ("I-80 Westbound,  I  76", "I-80, I-76"),
        ("Lake Shore Drive, I 90", "Lake Shore Drive, I-90"),
        ("East Street", "East Street"),  # a road named after a direction keeps its name
    ],
)
def test_route_label_tidies_mapbox_summaries(summary: str, label: str) -> None:
    assert route_label([{"summary": summary}]) == label


def test_gross_weight_in_metric_tons(settings) -> None:
    settings.TRUCK_TARE_LB = 35_000
    assert gross_weight_tons(45_000) == pytest.approx(80_000 / 2204.62262)  # ≈ 36.29 t
    assert gross_weight_tons(1_000_000) == 100.0  # API maximum


# --- Route options ------------------------------------------------------------


def test_two_alternatives_give_three_routes_sorted_by_duration(
    mocked: responses.RequestsMock,
) -> None:
    directions_mock(
        mocked,
        ok(
            mapbox_route(STRAIGHT, 54_000, "I 80, I 76 West"),
            mapbox_route(SOUTH, 60_000, "I-70"),
            mapbox_route(NORTH, 57_000, "I-90, I-29"),
        ),
    )
    result = get_route_options(ORIGIN, DESTINATION, DEPART, 35_000)

    assert [(r.id, r.label, r.source) for r in result.routes] == [
        ("A", "I-80, I-76", "mapbox"),
        ("B", "I-90, I-29", "mapbox"),
        ("C", "I-70", "mapbox"),
    ]
    assert not result.fewer_than_three and result.reason is None
    assert len(mocked.calls) == 1  # no via-point requests needed

    params = params_of(mocked.calls[0].request)
    assert params["alternatives"] == "true"
    assert params["geometries"] == "geojson"
    assert params["overview"] == "full"
    assert params["annotations"] == "distance,duration"
    assert params["max_weight"] == "31.75"  # (35,000 + 35,000 lb) in metric tons
    assert params["depart_at"] == DEPART.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert "waypoints" not in params


def test_past_departure_is_not_sent(mocked: responses.RequestsMock) -> None:
    directions_mock(
        mocked,
        ok(
            mapbox_route(STRAIGHT, 54_000, "a"),
            mapbox_route(NORTH, 57_000, "b"),
            mapbox_route(SOUTH, 60_000, "c"),
        ),
    )
    get_route_options(ORIGIN, DESTINATION, datetime.now(UTC) - timedelta(hours=1), 35_000)
    assert "depart_at" not in params_of(mocked.calls[0].request)


def test_one_route_is_filled_with_via_waypoint_routes(mocked: responses.RequestsMock) -> None:
    directions_mock(mocked, ok(mapbox_route(STRAIGHT, 54_000, "I-80")))
    result = get_route_options(ORIGIN, DESTINATION, DEPART, 35_000)

    assert len(result.routes) == 3
    assert not result.fewer_than_three
    assert [r.source for r in result.routes] == ["mapbox", "via_waypoint", "via_waypoint"]
    assert [r.id for r in result.routes] == ["A", "B", "C"]

    vias = via_requests(mocked)
    assert len(vias) == 2  # 12% left and 12% right were both distinct
    for request in vias:
        params = params_of(request)
        assert params["waypoints"] == "0;2"  # the middle point is a via point, not a stop
        assert params["alternatives"] == "false"
        assert params["max_weight"] == "31.75"

    # The two 12% candidates went out (in parallel, so in either order): about 12% of the
    # straight-line distance off the midpoint, one on each side.
    left, right = expected_vias()[:2]
    requested = [points_in(r)[1] for r in vias]
    assert any(same_point(p, left) for p in requested) and any(same_point(p, right) for p in requested)
    straight_km = distance_km(ORIGIN.lonlat, DESTINATION.lonlat)
    assert distance_km(left, right) == pytest.approx(2 * 0.12 * straight_km, rel=0.05)
    assert left[1] < right[1]  # facing west, left is south


def test_overlapping_candidate_is_dropped(mocked: responses.RequestsMock) -> None:
    primary = mapbox_route(STRAIGHT, 54_000, "I-80")
    left_12, right_12, left_25, right_25 = expected_vias()

    def left_12_snaps_back(request):
        if same_point(points_in(request)[1], left_12):  # Mapbox snapped it back onto the highway
            return ok(primary)
        return through_via(request)

    directions_mock(mocked, ok(primary), left_12_snaps_back)
    result = get_route_options(ORIGIN, DESTINATION, DEPART, 35_000)

    assert len(result.routes) == 3
    assert not result.fewer_than_three
    # Wave 1: 12% left (dropped) and 12% right (kept). Wave 2: both 25% points go out, and
    # 25% left is kept because candidates are judged in a fixed order, whatever answers first.
    assert len(via_requests(mocked)) == 4
    via_geometries = [r.geometry for r in result.routes if r.source == "via_waypoint"]
    assert any(same_point(p, right_12) for p in via_geometries[0] + via_geometries[1])
    assert any(same_point(p, left_25) for p in via_geometries[0] + via_geometries[1])
    assert not any(same_point(p, right_25) for g in via_geometries for p in g)


def test_fewer_than_three_when_no_distinct_route(mocked: responses.RequestsMock) -> None:
    directions_mock(
        mocked,
        ok(mapbox_route(STRAIGHT, 54_000, "I-80")),
        lambda request: {"code": "NoSegment", "routes": []},  # e.g. via point in water
    )
    result = get_route_options(ORIGIN, DESTINATION, DEPART, 35_000)

    assert [r.id for r in result.routes] == ["A"]
    assert result.fewer_than_three
    assert "Mapbox returned 1 route(s)" in (result.reason or "")
    assert len(via_requests(mocked)) == 4  # never more than 4 extra requests


def test_two_mapbox_routes_need_one_via_route(mocked: responses.RequestsMock) -> None:
    directions_mock(
        mocked,
        ok(mapbox_route(STRAIGHT, 54_000, "I-80"), mapbox_route(SOUTH, 60_000, "I-70")),
    )
    result = get_route_options(ORIGIN, DESTINATION, DEPART, 35_000)
    assert [r.source for r in result.routes].count("via_waypoint") == 1
    assert len(via_requests(mocked)) == 2  # one wave: both 12% points, the left one kept


def test_no_route_raises(mocked: responses.RequestsMock) -> None:
    directions_mock(mocked, {"code": "NoRoute", "routes": []})
    with pytest.raises(mapbox.NoRouteFound):
        get_route_options(ORIGIN, DESTINATION, DEPART, 35_000)


def test_results_are_cached(mocked: responses.RequestsMock) -> None:
    directions_mock(
        mocked,
        ok(
            mapbox_route(STRAIGHT, 54_000, "a"),
            mapbox_route(NORTH, 57_000, "b"),
            mapbox_route(SOUTH, 60_000, "c"),
        ),
    )
    nearby = LatLon(lat=ORIGIN.lat + 0.00001, lon=ORIGIN.lon)  # same at 4 decimals
    first = get_route_options(ORIGIN, DESTINATION, DEPART, 35_000)
    second = get_route_options(nearby, DESTINATION, DEPART, 35_000)
    assert first == second
    assert len(mocked.calls) == 1

    get_route_options(ORIGIN, DESTINATION, DEPART, 20_000)  # different load: new request
    assert len(mocked.calls) == 2


def test_timeout_is_upstream_error(mocked: responses.RequestsMock) -> None:
    mocked.get(DIRECTIONS_URL, body=requests.ConnectTimeout("timed out"))
    with pytest.raises(mapbox.UpstreamError):
        get_route_options(ORIGIN, DESTINATION, DEPART, 35_000)


def test_naive_departure_rejected() -> None:
    with pytest.raises(ValueError):
        get_route_options(ORIGIN, DESTINATION, datetime(2026, 12, 20, 8, 0), 35_000)
