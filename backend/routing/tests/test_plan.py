"""POST /api/plan/ and services/plan.py, with the routing and weather services faked."""

import gzip
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import responses
from django.test import Client

from routing.services import geocoding, mapbox, plan, weather
from routing.services.checkpoints import METERS_PER_MILE, build_checkpoints
from routing.services.directions import Route, RouteOptions
from routing.services.geocoding import Place
from routing.services.risk import RiskLevel, RouteOption, WeatherSample, classify_checkpoint, rank_routes, summarize_route

DEPART = (datetime.now(UTC) + timedelta(hours=2)).replace(second=0, microsecond=0)
LOAD = 25_000  # light enough that 50 mph gusts stay Severe (no load rule)


def make_route(route_id: str, base_lat: float, seconds_per_mile: float, zigzag: float = 0.0) -> Route:
    """100 one-mile segments heading east from lon -100 to -99, at base_lat (+ zigzag on odd points)."""
    geometry = [(-100.0 + i * 0.01, base_lat + (zigzag if i % 2 else 0.0)) for i in range(101)]
    return Route(
        id=route_id,
        label=f"Road {route_id}",
        source="mapbox" if route_id != "C" else "via_waypoint",
        distance_miles=100.0,
        duration_seconds=100 * seconds_per_mile,
        geometry=geometry,
        segment_distances_m=[METERS_PER_MILE] * 100,
        segment_durations_s=[seconds_per_mile] * 100,
    )


# A: fastest but Severe gusts on its eastern half. B: calm. C: Moderate gusts all the way.
ROUTES = [make_route("A", 40.0, 60), make_route("B", 41.0, 66, zigzag=0.01), make_route("C", 42.0, 72)]


def fake_weather(lat: float, lon: float) -> WeatherSample:
    if round(lat) == 40 and lon > -99.4:
        return WeatherSample(wind_speed_mph=20, wind_gust_mph=50, rain_in_hr=0, snow_in_hr=0)
    if round(lat) == 42:
        return WeatherSample(wind_speed_mph=15, wind_gust_mph=30, rain_in_hr=0, snow_in_hr=0)
    return WeatherSample(wind_speed_mph=5, wind_gust_mph=8, rain_in_hr=0, snow_in_hr=0.1)


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Fake routing, geocoding and weather; records the weather calls."""
    calls: dict[str, Any] = {"weather": [], "routes": []}

    def get_route_options(origin, destination, depart_at, load_lb):
        calls["routes"].append((origin, destination, depart_at, load_lb))
        return RouteOptions(routes=list(ROUTES), fewer_than_three=False, reason=None)

    def get_samples(points):
        calls["weather"].append(list(points))
        return [fake_weather(lat, lon) for lat, lon, _ in points]

    def find_place(query):
        if "nowhere" in query:
            raise mapbox.LocationNotFound(f"No place found for {query!r}")
        lon = -100.0 if "west" in query else -99.0
        return Place(name=query.title(), full_address=f"{query.title()}, USA", lat=40.0, lon=lon)

    monkeypatch.setattr(plan, "get_route_options", get_route_options)
    monkeypatch.setattr(plan, "get_samples", get_samples)
    monkeypatch.setattr(geocoding, "find_place", find_place)
    return calls


def body(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "origin": {"lat": 40.0, "lon": -100.0, "name": "Westville"},
        "destination": {"query": "east town"},
        "depart_at": DEPART.isoformat(),
        "load_lb": LOAD,
    }
    data.update(overrides)
    return data


def post(client: Client, url: str, data: Any, **extra: Any):
    payload = data if isinstance(data, str) else json.dumps(data)
    return client.post(url, data=payload, content_type="application/json", **extra)


# --- Response shape and ranking ---------------------------------------------------------


def test_plan_response_shape(client: Client, fakes) -> None:
    response = post(client, "/api/plan/", body())
    assert response.status_code == 200
    data = response.json()

    assert set(data) == {
        "request", "recommended_route_id", "recommendation_reason", "travel_advised", "warning",
        "fewer_than_three", "fewer_than_three_reason", "routes", "corridor", "meta",
    }  # fmt: skip
    assert data["request"] == {
        "origin": {"name": "Westville", "lat": 40.0, "lon": -100.0},
        "destination": {"name": "East Town, USA", "lat": 40.0, "lon": -99.0},
        "depart_at": DEPART.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "load_lb": LOAD,
        "interval_miles": 25,  # default
        "apply_hos": True,  # default
    }
    route = data["routes"][0]
    assert set(route) == {
        "id", "label", "source", "rank", "is_recommended", "distance_miles", "drive_seconds",
        "elapsed_seconds", "arrive_at", "summary", "geometry", "risk_segments", "checkpoints",
    }  # fmt: skip
    assert set(route["summary"]) == {
        "miles_by_level", "severe_miles", "high_miles", "avg_risk", "max_level", "has_no_travel"
    }  # fmt: skip
    checkpoint = route["checkpoints"][0]
    assert set(checkpoint) == {
        "index", "miles", "lat", "lon", "eta", "drive_seconds", "elapsed_seconds", "weather", "risk"
    }  # fmt: skip
    assert set(checkpoint["weather"]) == {"wind_mph", "gust_mph", "rain_in_hr", "snow_in_hr"}
    assert set(checkpoint["risk"]) == {
        "level", "label", "wind_level", "rain_level", "snow_level", "drivers", "reasons"
    }  # fmt: skip
    assert set(route["risk_segments"][0]) == {"start_mi", "end_mi", "level", "coordinates"}
    assert set(data["meta"]) == {"generated_at", "wind_metric", "hos_applied", "level_labels", "timing_ms"}
    assert set(data["meta"]["timing_ms"]) == {"routing", "weather", "total"}
    assert data["meta"]["level_labels"] == ["Low", "Moderate", "High", "Severe", "No Travel"]


def test_routes_come_in_rank_order_with_the_recommendation_first(client: Client, fakes) -> None:
    data = post(client, "/api/plan/", body()).json()
    assert [(r["id"], r["rank"], r["is_recommended"]) for r in data["routes"]] == [
        ("B", 1, True),  # calm, though slower than A
        ("C", 2, False),  # Moderate all the way
        ("A", 3, False),  # fastest, but 50 Severe miles
    ]
    assert data["recommended_route_id"] == "B"
    assert data["recommendation_reason"] == "Same severe and high miles; lower average risk (0.00 vs 1.00)"
    assert data["travel_advised"] is True and data["warning"] is None
    a = data["routes"][2]
    assert a["summary"]["severe_miles"] == 50
    assert a["summary"]["miles_by_level"] == [50, 0, 0, 50, 0]
    assert a["summary"]["max_level"] == RiskLevel.SEVERE


def test_recommendation_matches_rank_routes(client: Client, fakes) -> None:
    """Recompute the ranking straight from the risk engine and compare."""
    data = post(client, "/api/plan/", body(interval_miles=10)).json()
    options = []
    for route in ROUTES:
        checkpoints = build_checkpoints(route, 10, DEPART, apply_hos=True)
        risks = [classify_checkpoint(fake_weather(c.lat, c.lon), LOAD, "gusts") for c in checkpoints]
        summary = summarize_route([(c.distance_from_start_miles, r) for c, r in zip(checkpoints, risks)])
        options.append(RouteOption(route.id, summary, checkpoints[-1].elapsed_seconds))
    expected = rank_routes(options)

    assert data["recommended_route_id"] == expected.recommended_id
    assert [r["id"] for r in data["routes"]] == [o.route_id for o in expected.ranked]
    assert data["recommendation_reason"] == expected.explanation


def test_one_batched_weather_call_for_all_routes(client: Client, fakes) -> None:
    data = post(client, "/api/plan/", body()).json()
    assert len(fakes["weather"]) == 1
    assert len(fakes["weather"][0]) == sum(len(r["checkpoints"]) for r in data["routes"]) == 15


def test_all_no_travel_still_recommends_with_a_warning(client: Client, fakes, monkeypatch) -> None:
    monkeypatch.setattr(
        plan, "get_samples", lambda points: [WeatherSample(30, 60, 0, 0) for _ in points]
    )
    data = post(client, "/api/plan/", body()).json()
    assert data["travel_advised"] is False
    assert data["warning"] == "All routes cross No Travel conditions — consider delaying departure."
    assert data["recommended_route_id"] == "A"  # equal risk: the fastest


# --- Geometry, risk segments, checkpoints and corridor ----------------------------------


def test_risk_segment_miles_add_up_to_the_summary(client: Client, fakes) -> None:
    for interval in (10, 25, 50):
        data = post(client, "/api/plan/", body(interval_miles=interval)).json()
        for route in data["routes"]:
            per_level = [0.0] * 5
            for piece in route["risk_segments"]:
                per_level[piece["level"]] += piece["end_mi"] - piece["start_mi"]
            assert per_level == pytest.approx(route["summary"]["miles_by_level"], abs=0.02)


def test_risk_segments_follow_the_route(client: Client, fakes) -> None:
    data = post(client, "/api/plan/", body(interval_miles=25)).json()
    for route in data["routes"]:
        pieces, checkpoints = route["risk_segments"], route["checkpoints"]
        assert len(pieces) == len(checkpoints) - 1
        for piece, a, b in zip(pieces, checkpoints, checkpoints[1:]):
            assert (piece["start_mi"], piece["end_mi"]) == (a["miles"], b["miles"])
            assert piece["coordinates"][0] == [a["lon"], a["lat"]]
            assert piece["coordinates"][-1] == [b["lon"], b["lat"]]
            assert piece["level"] == max(a["risk"]["level"], b["risk"]["level"])
        for left, right in zip(pieces, pieces[1:]):
            assert left["coordinates"][-1] == right["coordinates"][0]  # no gaps

    zigzag = next(r for r in data["routes"] if r["id"] == "B")
    # Zigzag points survive simplification, so each 25-mile piece carries its 24 inner points.
    assert [len(p["coordinates"]) for p in zigzag["risk_segments"]] == [26, 26, 26, 26]


def test_geometry_is_simplified_for_the_browser(client: Client, fakes) -> None:
    data = post(client, "/api/plan/", body()).json()
    by_id = {r["id"]: r for r in data["routes"]}
    assert by_id["A"]["geometry"] == [[-100.0, 40.0], [-99.0, 40.0]]  # straight: ends only
    assert len(by_id["B"]["geometry"]) == 101  # zigzag of 0.01° is above the 0.0005° tolerance


def test_checkpoint_values(client: Client, fakes) -> None:
    data = post(client, "/api/plan/", body()).json()
    a = next(r for r in data["routes"] if r["id"] == "A")
    last = a["checkpoints"][-1]
    assert last["miles"] == 100
    assert last["drive_seconds"] == a["drive_seconds"] == 6000
    assert last["eta"] == a["arrive_at"] == (DEPART + timedelta(seconds=6000)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert last["weather"] == {"wind_mph": 20, "gust_mph": 50, "rain_in_hr": 0, "snow_in_hr": 0}
    assert last["risk"] == {
        "level": 3,
        "label": "Severe",
        "wind_level": 3,
        "rain_level": 0,
        "snow_level": 0,
        "drivers": ["wind"],
        "reasons": ["Gusts 50 mph → Severe"],
    }


def test_corridor_is_downsampled_in_rank_order(client: Client, fakes) -> None:
    data = post(client, "/api/plan/", body()).json()
    corridor = data["corridor"]
    assert len(corridor) == 3
    assert corridor[0][0] == [-100.0, 41.0]  # route B, ranked first
    assert 9 <= len(corridor[0]) <= 13  # 100 miles ≈ 161 km at about 15 km spacing


def test_apply_hos_false_is_echoed(client: Client, fakes) -> None:
    data = post(client, "/api/plan/", body(apply_hos=False)).json()
    assert data["request"]["apply_hos"] is False and data["meta"]["hos_applied"] is False


def test_coordinates_without_a_name_get_one(client: Client, fakes) -> None:
    data = post(client, "/api/plan/", body(origin={"lat": 40.0, "lon": -100.0})).json()
    assert data["request"]["origin"]["name"] == "40.0000, -100.0000"


def test_gzip(client: Client, fakes) -> None:
    response = post(client, "/api/plan/", body(), HTTP_ACCEPT_ENCODING="gzip")
    assert response["Content-Encoding"] == "gzip"
    assert json.loads(gzip.decompress(response.content))["recommended_route_id"] == "B"


# --- Validation ---------------------------------------------------------------------


def error_of(response) -> dict[str, Any]:
    assert response.status_code == 400, response.content
    return response.json()["error"]


@pytest.mark.parametrize(
    ("overrides", "field", "message"),
    [
        ({"origin": None}, "origin", "Origin: This field may not be null."),
        ({"origin": {"lat": 40.0}}, "origin", "Origin: Give lat and lon, or a query."),
        ({"origin": {"lat": 40, "lon": -100, "query": "x town"}}, "origin", "Origin: Give either lat and lon, or a query, not both."),
        ({"origin": {"query": "ab"}}, "origin.query", "Origin query: Enter at least 3 characters."),
        ({"origin": {"lat": 91, "lon": -100}}, "origin.lat", "Origin lat: Ensure this value is less than or equal to 90."),
        ({"depart_at": "2026-12-19T06:00:00"}, "depart_at", "Departure time must include a UTC offset"),
        ({"depart_at": "tomorrow"}, "depart_at", "Departure time: Enter an ISO 8601 date and time"),
        ({"load_lb": 0}, "load_lb", "Load weight must be a whole number of pounds from 1 to 80,000."),
        ({"load_lb": 80_001}, "load_lb", "Load weight must be a whole number of pounds from 1 to 80,000."),
        ({"load_lb": 35_000.5}, "load_lb", "Load weight must be a whole number of pounds from 1 to 80,000."),
        ({"load_lb": "heavy"}, "load_lb", "Load weight must be a whole number of pounds from 1 to 80,000."),
        ({"interval_miles": 20}, "interval_miles", "Checkpoint interval must be 10, 25 or 50 miles."),
    ],
)
def test_validation_errors(client: Client, fakes, overrides: dict, field: str, message: str) -> None:
    error = error_of(post(client, "/api/plan/", body(**overrides)))
    assert error["code"] == "invalid_request"
    assert error["message"].startswith(message)
    assert field in error["fields"]
    assert fakes["routes"] == []  # nothing was planned


def test_missing_fields(client: Client, fakes) -> None:
    error = error_of(post(client, "/api/plan/", {}))
    assert set(error["fields"]) == {"origin", "destination", "depart_at", "load_lb"}


@pytest.mark.parametrize(
    ("depart_at", "message"),
    [
        (datetime.now(UTC) - timedelta(hours=2), "Departure time is more than 1 hour in the past."),
        (datetime.now(UTC) + timedelta(days=5, hours=1), "Departure time is more than 5 days ahead"),
    ],
)
def test_departure_out_of_range(client: Client, fakes, depart_at: datetime, message: str) -> None:
    error = error_of(post(client, "/api/plan/", body(depart_at=depart_at.isoformat())))
    assert error["message"].startswith(message)
    assert "depart_at" in error["fields"]


def test_same_location_is_rejected(client: Client, fakes) -> None:
    error = error_of(
        post(client, "/api/plan/", body(destination={"lat": 40.005, "lon": -100.005}))  # about 0.4 mi
    )
    assert error == {"code": "same_location", "message": "Origin and destination are less than 1 mile apart."}


def test_same_location_after_geocoding(client: Client, fakes) -> None:
    error = error_of(post(client, "/api/plan/", body(destination={"query": "west end"})))
    assert error["code"] == "same_location"


def test_malformed_json(client: Client, fakes) -> None:
    error = error_of(post(client, "/api/plan/", "{not json"))
    assert error == {"code": "malformed_request", "message": "The request body is not valid JSON."}


def test_get_is_not_allowed(client: Client) -> None:
    response = client.get("/api/plan/")
    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"


# --- Upstream failures -----------------------------------------------------------------


def raising(exc: Exception):
    def fail(*args: Any, **kwargs: Any):
        raise exc

    return fail


@pytest.mark.parametrize(
    ("target", "exc", "status", "code", "message"),
    [
        ("routes", mapbox.NoRouteFound("Mapbox found no route (NoRoute)"), 404, "no_route",
         "No drivable route was found between these places."),
        ("routes", mapbox.UpstreamError("Mapbox is unavailable (HTTP 502)"), 503, "routing_unavailable",
         "Routing service is unavailable right now, try again in a minute."),
        ("routes", mapbox.RateLimited("Mapbox rate limit exceeded"), 503, "routing_busy",
         "Routing service is busy, try again in a minute."),
        ("routes", mapbox.ConfigError("MAPBOX_TOKEN is not set"), 503, "service_not_configured",
         "Routing service is not configured."),
        ("weather", weather.WeatherBusy("Open-Meteo rate limit reached"), 503, "weather_busy",
         "Weather service is busy, try again in a minute."),
        ("weather", weather.WeatherUnavailable("Open-Meteo returned HTTP 502"), 503, "weather_unavailable",
         "Weather data is unavailable: Open-Meteo returned HTTP 502"),
        ("weather", RuntimeError("boom pk.secret-token"), 500, "server_error",
         "Something went wrong on our side. Please try again."),
    ],
)  # fmt: skip
def test_upstream_failures_map_to_error_codes(
    client: Client, fakes, monkeypatch, target: str, exc: Exception, status: int, code: str, message: str
) -> None:
    monkeypatch.setattr(plan, "get_route_options" if target == "routes" else "get_samples", raising(exc))
    response = post(client, "/api/plan/", body())
    assert response.status_code == status
    assert response.json() == {"error": {"code": code, "message": message}}
    assert b"Traceback" not in response.content and b"pk." not in response.content


def test_location_not_found_names_the_place(client: Client, fakes) -> None:
    response = post(client, "/api/plan/", body(destination={"query": "nowhere special"}))
    assert response.status_code == 404
    assert response.json()["error"] == {
        "code": "location_not_found",
        "message": "Destination not found: no place matches 'nowhere special'.",
    }


def test_open_meteo_429_end_to_end(client: Client, fakes, monkeypatch, mocked: responses.RequestsMock) -> None:
    monkeypatch.setattr(plan, "get_samples", weather.get_samples)  # the real client, HTTP mocked
    mocked.add(responses.GET, weather.FORECAST_URL, status=429, json={"error": True, "reason": "Too many"})
    response = post(client, "/api/plan/", body())
    assert response.status_code == 503
    assert response.json()["error"] == {
        "code": "weather_busy",
        "message": "Weather service is busy, try again in a minute.",
    }


def test_unknown_url_uses_the_error_shape(client: Client, settings) -> None:
    settings.DEBUG = False
    response = client.get("/api/nothing-here/")
    assert response.status_code == 404
    assert response.json() == {"error": {"code": "not_found", "message": "Not found."}}
