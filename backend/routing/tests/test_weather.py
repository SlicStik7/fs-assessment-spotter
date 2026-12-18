import json
from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
import responses

from routing.services import weather
from routing.services.risk import WeatherSample
from routing.services.weather import (
    CHUNK_SIZE,
    FORECAST_URL,
    WeatherUnavailable,
    cell_of,
    forecast_hour,
    get_hourly_series,
    get_samples,
    parse_series,
)

NOW = datetime(2026, 12, 19, 5, 30, tzinfo=UTC)
SERIES_START = datetime(2026, 12, 19, 3, 0, tzinfo=UTC)  # current hour - 2 h, as Open-Meteo returns it
HOURS = 48


def ts(moment: datetime) -> int:
    return int(moment.timestamp())


def location(hours: int = HOURS, **columns: list[Any]) -> dict[str, Any]:
    """One Open-Meteo location (timeformat=unixtime). Hour i has wind i mph, gusts i + 10 mph."""
    hourly: dict[str, list[Any]] = {
        "time": [ts(SERIES_START) + 3600 * i for i in range(hours)],
        "wind_speed_10m": [float(i) for i in range(hours)],
        "wind_gusts_10m": [float(i + 10) for i in range(hours)],
        "rain": [0.10] * hours,
        "showers": [0.05] * hours,
        "snowfall": [0.0] * hours,
    }
    hourly.update(columns)
    return {"latitude": 41.9, "longitude": -87.6, "utc_offset_seconds": 0, "hourly": hourly}


def query(request: Any) -> dict[str, list[str]]:
    return parse_qs(urlsplit(request.url).query)


def requested_cells(request: Any) -> list[tuple[float, float]]:
    q = query(request)
    lats = [float(v) for v in q["latitude"][0].split(",")]
    lons = [float(v) for v in q["longitude"][0].split(",")]
    return list(zip(lats, lons))


def open_meteo_mock(mocked: responses.RequestsMock, make=location) -> None:
    """Answer every request with one location per requested cell, as a list (or an object for one)."""

    def callback(request: Any) -> tuple[int, dict, str]:
        cells = requested_cells(request)
        body: Any = [make() for _ in cells]
        return 200, {}, json.dumps(body[0] if len(body) == 1 else body)

    mocked.add_callback(responses.GET, FORECAST_URL, callback=callback)


@pytest.fixture(autouse=True)
def fixed_now(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(weather, "_now", lambda: NOW)


# --- ETA hour and cells ------------------------------------------------------------


@pytest.mark.parametrize(
    ("eta", "hour"),
    [
        (datetime(2026, 12, 19, 14, 0, tzinfo=UTC), datetime(2026, 12, 19, 14, 0, tzinfo=UTC)),  # on the hour
        (datetime(2026, 12, 19, 14, 20, tzinfo=UTC), datetime(2026, 12, 19, 15, 0, tzinfo=UTC)),  # mid-hour: up
        (datetime(2026, 12, 19, 14, 0, 1, tzinfo=UTC), datetime(2026, 12, 19, 15, 0, tzinfo=UTC)),
        (datetime(2026, 12, 19, 14, 59, 59, 999999, tzinfo=UTC), datetime(2026, 12, 19, 15, 0, tzinfo=UTC)),
        (datetime(2026, 12, 31, 23, 30, tzinfo=UTC), datetime(2027, 1, 1, 0, 0, tzinfo=UTC)),  # across a year
        (datetime(2026, 12, 19, 8, 20, tzinfo=timezone(timedelta(hours=-6))),
         datetime(2026, 12, 19, 15, 0, tzinfo=UTC)),  # other zones in UTC
    ],
)
def test_forecast_hour_rounds_up_to_the_next_whole_hour(eta: datetime, hour: datetime) -> None:
    assert forecast_hour(eta) == ts(hour)


def test_forecast_hour_needs_a_timezone() -> None:
    with pytest.raises(ValueError):
        forecast_hour(datetime(2026, 12, 19, 14, 20))


@pytest.mark.parametrize(
    ("point", "cell"),
    [
        ((41.8820, -87.6324), (41.9, -87.6)),
        ((41.85, -87.65), (41.9, -87.6)),  # halves round up (towards +infinity)
        ((41.849, -87.651), (41.8, -87.7)),
        ((39.7417, -104.9861), (39.7, -105.0)),
        ((-0.04, 0.04), (0.0, 0.0)),  # no -0.0
    ],
)
def test_cell_rounding(point: tuple[float, float], cell: tuple[float, float]) -> None:
    assert cell_of(*point) == cell
    assert repr(cell_of(*point)) == repr(cell)


# --- Parsing -----------------------------------------------------------------------


def test_parse_multi_location_response(mocked: responses.RequestsMock) -> None:
    chicago = location(wind_speed_10m=[12.0] * HOURS, wind_gusts_10m=[30.0] * HOURS)
    denver = location(rain=[0.2] * HOURS, showers=[0.15] * HOURS, snowfall=[0.7] * HOURS)
    # Cells are requested sorted (Denver's 39.7 first) and the list comes back in request order.
    mocked.add(responses.GET, FORECAST_URL, json=[denver, chicago])
    eta = datetime(2026, 12, 19, 9, 0, tzinfo=UTC)  # hour index 6

    samples = get_samples([(41.88, -87.63, eta), (39.74, -104.99, eta)])

    request = mocked.calls[0].request
    q = query(request)
    assert requested_cells(request) == [(39.7, -105.0), (41.9, -87.6)]
    assert q["hourly"] == ["wind_speed_10m,wind_gusts_10m,rain,showers,snowfall"]
    assert q["wind_speed_unit"] == ["mph"]
    assert q["precipitation_unit"] == ["inch"]
    assert q["timezone"] == ["GMT"]
    assert q["timeformat"] == ["unixtime"]
    assert q["past_hours"] == ["2"] and q["forecast_hours"] == ["384"]

    as_tuples = [(s.wind_speed_mph, s.wind_gust_mph, s.rain_in_hr, s.snow_in_hr) for s in samples]
    assert as_tuples == [
        pytest.approx((12.0, 30.0, 0.15, 0.0)),  # Chicago, in input order
        pytest.approx((6.0, 16.0, 0.35, 0.7)),  # Denver
    ]
    assert all(isinstance(s, WeatherSample) for s in samples)


def test_rain_is_rain_plus_showers() -> None:
    series = parse_series(location(rain=[0.12] * HOURS, showers=[0.2] * HOURS))
    assert series.rain_in_hr[0] == pytest.approx(0.32)
    # 0.12 + 0.2 = 0.32 in/hr is High; rain alone (0.12) would only be Moderate.


def test_single_location_object_is_accepted(mocked: responses.RequestsMock) -> None:
    mocked.add(responses.GET, FORECAST_URL, json=location())
    [sample] = get_samples([(41.88, -87.63, datetime(2026, 12, 19, 3, 0, tzinfo=UTC))])
    assert sample.wind_speed_mph == 0.0  # first hour of the series


def test_eta_mid_hour_uses_the_following_hour(mocked: responses.RequestsMock) -> None:
    open_meteo_mock(mocked)
    [sample] = get_samples([(41.88, -87.63, datetime(2026, 12, 19, 9, 20, tzinfo=UTC))])
    assert sample.wind_speed_mph == 7.0  # 10:00 is hour index 7 from 03:00


@pytest.mark.parametrize(
    "broken",
    [
        {"latitude": 1},  # no hourly
        {"hourly": {"time": [0, 3600]}},  # no variables
        {"hourly": {**location()["hourly"], "time": []}},
    ],
)
def test_unreadable_location_raises(broken: dict) -> None:
    with pytest.raises(WeatherUnavailable):
        parse_series(broken)


def test_columns_of_the_wrong_length_raise() -> None:
    with pytest.raises(WeatherUnavailable, match="wrong length"):
        parse_series(location(rain=[0.0] * (HOURS - 1)))


def test_non_hourly_times_raise() -> None:
    times = [ts(SERIES_START) + 1800 * i for i in range(HOURS)]
    with pytest.raises(WeatherUnavailable, match="not hourly"):
        parse_series(location(time=times))


# --- Cells, dedupe and chunking ----------------------------------------------------


def test_points_in_the_same_cell_are_fetched_once_across_routes(mocked: responses.RequestsMock) -> None:
    open_meteo_mock(mocked)
    eta = datetime(2026, 12, 19, 8, 0, tzinfo=UTC)
    route_a = [(41.88, -87.63, eta), (41.12, -90.01, eta), (40.50, -93.20, eta)]
    route_b = [(41.90, -87.61, eta), (41.10, -89.99, eta), (38.80, -94.60, eta)]  # shares 2 cells with A

    samples = get_samples(route_a + route_b)

    assert len(samples) == 6
    assert len(mocked.calls) == 1
    assert sorted(requested_cells(mocked.calls[0].request)) == [
        (38.8, -94.6), (40.5, -93.2), (41.1, -90.0), (41.9, -87.6)
    ]


def distinct_points(n: int) -> list[tuple[float, float, datetime]]:
    eta = datetime(2026, 12, 19, 8, 0, tzinfo=UTC)
    return [(30.0 + (i // 50) * 0.1, -100.0 + (i % 50) * 0.1, eta) for i in range(n)]


@pytest.mark.parametrize(("n", "chunks"), [(100, [100]), (101, [100, 1]), (250, [100, 100, 50])])
def test_chunks_of_at_most_100_locations(mocked: responses.RequestsMock, n: int, chunks: list[int]) -> None:
    open_meteo_mock(mocked)
    samples = get_samples(distinct_points(n))
    assert len(samples) == n
    sizes = sorted((len(requested_cells(c.request)) for c in mocked.calls), reverse=True)
    assert sizes == chunks
    assert max(sizes) <= CHUNK_SIZE


# --- Cache -------------------------------------------------------------------------


def test_cached_cells_are_not_fetched_again(mocked: responses.RequestsMock) -> None:
    open_meteo_mock(mocked)
    eta = datetime(2026, 12, 19, 8, 0, tzinfo=UTC)
    first = get_samples([(41.88, -87.63, eta), (39.74, -104.99, eta)])
    again = get_samples([(41.88, -87.63, eta + timedelta(hours=3)), (39.74, -104.99, eta)])
    assert len(mocked.calls) == 1
    assert again[1] == first[1]

    get_samples([(41.88, -87.63, eta), (35.0, -90.0, eta)])  # one new cell
    assert len(mocked.calls) == 2
    assert requested_cells(mocked.calls[1].request) == [(35.0, -90.0)]


def test_cache_is_refreshed_in_a_new_hour(mocked: responses.RequestsMock, monkeypatch) -> None:
    open_meteo_mock(mocked)
    eta = datetime(2026, 12, 19, 8, 0, tzinfo=UTC)
    get_samples([(41.88, -87.63, eta)])
    monkeypatch.setattr(weather, "_now", lambda: NOW + timedelta(minutes=29))  # 05:59, same hour
    get_samples([(41.88, -87.63, eta)])
    assert len(mocked.calls) == 1
    monkeypatch.setattr(weather, "_now", lambda: NOW + timedelta(minutes=31))  # 06:01, next hour
    get_samples([(41.88, -87.63, eta)])
    assert len(mocked.calls) == 2


# --- Missing data and errors -------------------------------------------------------


@pytest.mark.parametrize("variable", ["wind_speed_10m", "wind_gusts_10m", "rain", "showers", "snowfall"])
def test_missing_value_raises(mocked: responses.RequestsMock, variable: str) -> None:
    values: list[Any] = [0.0] * HOURS
    values[5] = None  # 08:00
    open_meteo_mock(mocked, make=lambda: location(**{variable: values}))
    with pytest.raises(WeatherUnavailable, match="Open-Meteo has no .* at 2026-12-19 08:00 UTC"):
        get_samples([(41.88, -87.63, datetime(2026, 12, 19, 7, 30, tzinfo=UTC))])


def test_missing_value_elsewhere_in_the_series_is_fine(mocked: responses.RequestsMock) -> None:
    values: list[Any] = [0.0] * HOURS
    values[-1] = None  # the far end of the forecast is often empty
    open_meteo_mock(mocked, make=lambda: location(rain=values))
    [sample] = get_samples([(41.88, -87.63, datetime(2026, 12, 19, 7, 30, tzinfo=UTC))])
    assert sample.rain_in_hr == pytest.approx(0.05)


@pytest.mark.parametrize(
    "eta",
    [
        SERIES_START + timedelta(hours=HOURS - 1, minutes=1),  # rounds up past the last hour
        SERIES_START + timedelta(days=3),
        SERIES_START - timedelta(hours=1),  # before the first hour
    ],
)
def test_eta_outside_the_forecast_raises(mocked: responses.RequestsMock, eta: datetime) -> None:
    open_meteo_mock(mocked)
    with pytest.raises(WeatherUnavailable, match="the forecast covers 2026-12-19 03:00 to 2026-12-21 02:00 UTC"):
        get_samples([(41.88, -87.63, eta)])


def test_timeout_raises(mocked: responses.RequestsMock) -> None:
    mocked.add(responses.GET, FORECAST_URL, body=requests.ReadTimeout("read timed out"))
    with pytest.raises(WeatherUnavailable, match="did not respond within 15 s") as info:
        get_samples([(41.88, -87.63, NOW)])
    assert info.value.__cause__ is None and info.value.__suppress_context__


def test_connection_error_raises(mocked: responses.RequestsMock) -> None:
    mocked.add(responses.GET, FORECAST_URL, body=requests.ConnectionError("refused"))
    with pytest.raises(WeatherUnavailable, match="Could not reach Open-Meteo"):
        get_samples([(41.88, -87.63, NOW)])


@pytest.mark.parametrize(
    ("status", "body", "message"),
    [
        (400, {"error": True, "reason": "Latitude must be in range of -90 to 90"}, "rejected the request: Latitude"),
        (429, {"error": True, "reason": "Too many requests"}, "rate limit"),
        (502, None, "HTTP 502"),
    ],
)
def test_http_errors_raise(mocked: responses.RequestsMock, status: int, body: Any, message: str) -> None:
    mocked.add(responses.GET, FORECAST_URL, status=status, json=body)
    with pytest.raises(WeatherUnavailable, match=message):
        get_samples([(41.88, -87.63, NOW)])


def test_wrong_number_of_locations_raises(mocked: responses.RequestsMock) -> None:
    mocked.add(responses.GET, FORECAST_URL, json=[location()])
    with pytest.raises(WeatherUnavailable, match="1 locations for 2 requested"):
        get_samples([(41.88, -87.63, NOW), (39.74, -104.99, NOW)])


def test_failed_fetch_is_not_cached(mocked: responses.RequestsMock) -> None:
    mocked.add(responses.GET, FORECAST_URL, status=503)
    with pytest.raises(WeatherUnavailable):
        get_samples([(41.88, -87.63, NOW)])
    mocked.replace(responses.GET, FORECAST_URL, json=location())
    assert len(get_samples([(41.88, -87.63, NOW)])) == 1
    assert len(mocked.calls) == 2


# --- Hourly series for the heatmap ---------------------------------------------------


def test_hourly_series_per_cell(mocked: responses.RequestsMock) -> None:
    open_meteo_mock(mocked)
    start = datetime(2026, 12, 19, 5, 30, tzinfo=UTC)  # covered by the 06:00 value (index 3)
    result = get_hourly_series([(41.88, -87.63), (41.90, -87.61), (39.74, -104.99)], start, hours=4)

    assert list(result) == [(41.9, -87.6), (39.7, -105.0)]  # deduplicated, in first-seen order
    assert [s.wind_speed_mph for s in result[(41.9, -87.6)]] == [3.0, 4.0, 5.0, 6.0]
    assert len(mocked.calls) == 1


def test_hourly_series_beyond_the_forecast_raises(mocked: responses.RequestsMock) -> None:
    open_meteo_mock(mocked)
    with pytest.raises(WeatherUnavailable):
        get_hourly_series([(41.88, -87.63)], NOW, hours=HOURS)  # starts at index 3: runs past the end


def test_hourly_series_needs_at_least_one_hour() -> None:
    with pytest.raises(ValueError):
        get_hourly_series([(41.88, -87.63)], NOW, hours=0)


def test_rate_limit_is_weather_busy(mocked: responses.RequestsMock) -> None:
    mocked.add(responses.GET, FORECAST_URL, status=429, json={"error": True, "reason": "Too many requests"})
    with pytest.raises(weather.WeatherBusy):
        get_samples([(41.88, -87.63, NOW)])
