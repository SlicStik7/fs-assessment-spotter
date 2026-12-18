"""POST /api/heatmap/ and services/heatmap.py."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import responses
from django.test import Client

from routing.services import heatmap, weather
from routing.services.geo import distance_km
from routing.services.heatmap import (
    MAX_POINTS,
    RADIUS_KM,
    CorridorTooLarge,
    build_heatmap,
    corridor_grid,
    floor_hour,
    lattice_near,
)
from routing.services.risk import WeatherSample

DEPART = (datetime.now(UTC) + timedelta(hours=2)).replace(minute=20, second=0, microsecond=0)


def line(start: tuple[float, float], end: tuple[float, float], n: int) -> list[tuple[float, float]]:
    return [
        (start[0] + (end[0] - start[0]) * i / (n - 1), start[1] + (end[1] - start[1]) * i / (n - 1))
        for i in range(n)
    ]


SHORT = line((-105.0, 41.1), (-104.0, 41.1), 6)  # about 84 km
CHICAGO_DENVER = line((-87.63, 41.88), (-104.99, 39.74), 100)  # about 1480 km
COAST_TO_COAST = line((-122.4, 37.8), (-74.0, 40.7), 300)  # about 4100 km


def on_lattice(value: float, spacing: float) -> bool:
    steps = value / spacing
    return abs(steps - round(steps)) < 1e-6


# --- Grid -----------------------------------------------------------------------------


def test_short_corridor_uses_the_finest_spacing() -> None:
    points, spacing = corridor_grid(SHORT)
    assert spacing == 0.25
    assert 0 < len(points) <= MAX_POINTS


@pytest.mark.parametrize("corridor", [CHICAGO_DENVER, COAST_TO_COAST, CHICAGO_DENVER + COAST_TO_COAST])
def test_grid_is_capped_at_250_points(corridor) -> None:
    points, spacing = corridor_grid(corridor)
    assert len(points) <= MAX_POINTS
    assert spacing > 0.25  # too many points at 0.25°, so the spacing widened
    # ...but only as far as needed: the previous spacing would have been over the cap.
    previous = heatmap.SPACINGS_DEG[heatmap.SPACINGS_DEG.index(spacing) - 1]
    assert lattice_near(corridor, previous, RADIUS_KM, limit=MAX_POINTS) is None


@pytest.mark.parametrize("corridor", [SHORT, CHICAGO_DENVER, COAST_TO_COAST])
def test_points_snap_to_the_lattice(corridor) -> None:
    points, spacing = corridor_grid(corridor)
    for lon, lat in points:
        assert on_lattice(lon, spacing) and on_lattice(lat, spacing)


def test_snapping_makes_nearby_corridors_share_points() -> None:
    shifted = [(lon + 0.004, lat - 0.003) for lon, lat in SHORT]  # a few hundred metres
    a, _ = corridor_grid(SHORT)
    b, _ = corridor_grid(shifted)
    assert len(set(a) & set(b)) >= 0.8 * len(a)


def test_grid_holds_exactly_the_lattice_points_within_60_km() -> None:
    points, spacing = corridor_grid(SHORT)
    expected = set()
    for i in range(int(39 / spacing), int(44 / spacing)):
        for j in range(int(-108 / spacing), int(-101 / spacing)):
            p = (round(j * spacing, 4), round(i * spacing, 4))
            if any(distance_km(p, c) <= RADIUS_KM for c in SHORT):
                expected.add(p)
    assert set(points) == expected


def test_points_are_sorted_south_to_north_then_west_to_east() -> None:
    points, _ = corridor_grid(SHORT)
    assert points == sorted(points, key=lambda p: (p[1], p[0]))


def test_corridor_too_large() -> None:
    with pytest.raises(CorridorTooLarge):
        corridor_grid(COAST_TO_COAST, max_points=3)


def test_empty_corridor() -> None:
    with pytest.raises(ValueError):
        corridor_grid([])


# --- Hours and scores -------------------------------------------------------------------


@pytest.fixture
def fake_series(monkeypatch: pytest.MonkeyPatch):
    """Every cell gets the same hourly samples: gusts of `gusts[h]` mph at hour h."""
    state: dict[str, Any] = {"gusts": [10.0] * 49, "calls": []}

    def get_hourly_series(cells, start, hours):
        cells = list(cells)
        state["calls"].append((cells, start, hours))
        samples = [WeatherSample(0.0, state["gusts"][h], 0.0, 0.0) for h in range(hours)]
        return {weather.cell_of(lat, lon): samples for lat, lon in cells}

    monkeypatch.setattr(heatmap, "get_hourly_series", get_hourly_series)
    return state


def test_49_hourly_entries_from_departure_rounded_down(fake_series) -> None:
    result = build_heatmap([SHORT], DEPART, 35_000)
    first = int(DEPART.replace(minute=0).timestamp())
    assert result["hours"] == [first + 3600 * h for h in range(49)]
    assert len(result["scores"]) == len(result["levels"]) == len(result["points"])
    assert all(len(row) == 49 for row in result["scores"] + result["levels"])
    [(cells, start, hours)] = fake_series["calls"]
    assert hours == 49 and start == DEPART.replace(minute=0)
    assert len(cells) == len(result["points"])


def test_scores_are_continuous_at_band_edges(fake_series) -> None:
    fake_series["gusts"][:5] = [0.0, 12.5, 25.0, 30.0, 55.0]
    result = build_heatmap([SHORT], DEPART, 10_000)
    assert result["scores"][0][:5] == [0.0, 0.5, 1.0, 1.5, 4.0]
    assert result["levels"][0][:5] == [0, 0, 1, 1, 4]


def test_load_rules_change_scores(fake_series) -> None:
    fake_series["gusts"][:2] = [40.0, 50.0]
    light = build_heatmap([SHORT], DEPART, 30_000)
    heavy = build_heatmap([SHORT], DEPART, 40_001)
    assert light["scores"][0][:2] == [2.5, 3.5]  # High, Severe
    assert light["levels"][0][:2] == [2, 3]
    assert heavy["scores"][0][:2] == [3.5, 4.0]  # Severe (>40,000 lb), No Travel (>30,000 lb)
    assert heavy["levels"][0][:2] == [3, 4]


def test_response_is_compact(fake_series) -> None:
    fake_series["gusts"][0] = 31.234567
    result = build_heatmap([SHORT], DEPART, 10_000)
    assert set(result) == {"hours", "points", "scores", "levels", "spacing_deg"}
    assert result["scores"][0][0] == 1.62
    assert all(isinstance(v, int) for v in result["levels"][0])


def test_floor_hour() -> None:
    assert floor_hour(datetime(2026, 12, 19, 6, 0, tzinfo=UTC)) == int(datetime(2026, 12, 19, 6, tzinfo=UTC).timestamp())
    assert floor_hour(datetime(2026, 12, 19, 6, 59, 59, tzinfo=UTC)) == int(
        datetime(2026, 12, 19, 6, tzinfo=UTC).timestamp()
    )


def test_repeated_heatmaps_hit_the_weather_cache(mocked: responses.RequestsMock, monkeypatch) -> None:
    now = datetime.now(UTC)
    start = int(now.timestamp()) // 3600 * 3600 - 7200

    def callback(request):
        n = len(request.url.split("latitude=")[1].split("&")[0].split("%2C"))
        location = {
            "hourly": {
                "time": [start + 3600 * i for i in range(200)],
                **{name: [0.0] * 200 for name in weather.HOURLY_VARIABLES},
            }
        }
        return 200, {}, json.dumps([location] * n if n > 1 else location)

    mocked.add_callback(responses.GET, weather.FORECAST_URL, callback=callback)
    first = build_heatmap([SHORT], DEPART, 35_000)
    calls = len(mocked.calls)
    assert calls == 1  # all cells in one chunk
    second = build_heatmap([SHORT], DEPART, 35_000)
    assert second == first
    assert len(mocked.calls) == calls  # same lattice, same cells: all from the cache


# --- Endpoint ------------------------------------------------------------------------


def post(client: Client, data: Any):
    return client.post("/api/heatmap/", data=json.dumps(data), content_type="application/json")


def request_body(**overrides: Any) -> dict[str, Any]:
    data = {"corridor": [[list(p) for p in SHORT]], "depart_at": DEPART.isoformat(), "load_lb": 35_000}
    data.update(overrides)
    return data


def test_heatmap_endpoint(client: Client, fake_series) -> None:
    response = post(client, request_body())
    assert response.status_code == 200
    data = response.json()
    assert len(data["hours"]) == 49
    assert data["spacing_deg"] == 0.25
    assert len(data["points"]) == len(data["scores"])


@pytest.mark.parametrize(
    ("corridor", "message"),
    [
        ("nope", "Corridor must be a list of lines"),
        ([[[-104.0]]], "Corridor must be a list of lines"),
        ([[["a", "b"]]], "Corridor must be a list of lines"),
        ([[[-200.0, 41.0]]], "Corridor points must be [lon, lat]"),
        ([[]], "Corridor needs at least one point."),
        ([[[-104.0, 41.0]]] * 6, "Corridor is too large"),
        ([[[-104.0, 41.0]] * 3001], "Corridor is too large"),
    ],
)
def test_heatmap_validation(client: Client, fake_series, corridor: Any, message: str) -> None:
    response = post(client, request_body(corridor=corridor))
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "invalid_request"
    assert error["message"].startswith(message)
    assert fake_series["calls"] == []


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"depart_at": "2026-12-19T06:00:00"}, "depart_at"),
        ({"depart_at": (datetime.now(UTC) + timedelta(days=6)).isoformat()}, "depart_at"),
        ({"load_lb": 0}, "load_lb"),
    ],
)
def test_heatmap_validation_of_departure_and_load(client: Client, fake_series, overrides, field) -> None:
    response = post(client, request_body(**overrides))
    assert response.status_code == 400
    assert field in response.json()["error"]["fields"]
