"""Open-Meteo forecast client: hourly wind, rain and snow per 0.1° grid cell.

Points are rounded to 0.1° cells (about 11 km) and each unique cell is fetched once,
so overlapping routes and the heatmap share data. A cell's hourly series is cached for
30 min, keyed by cell and the current UTC hour. Missing cells are fetched in chunks of
up to 100 locations, at most 4 requests in parallel.

Open-Meteo's rain, showers and snowfall are sums over the PRECEDING hour, and
wind_gusts_10m is the preceding hour's maximum. A value stamped 15:00 therefore covers
14:00-15:00, so an ETA is matched to the next whole hour (14:20 -> 15:00; 14:00 -> 14:00).

Missing values and ETAs outside the forecast raise WeatherUnavailable: never treated as Low.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import requests
from django.core.cache import cache

from .risk import WeatherSample

logger = logging.getLogger(__name__)

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
HOURLY_VARIABLES = ("wind_speed_10m", "wind_gusts_10m", "rain", "showers", "snowfall")
CELLS_PER_DEGREE = 10  # 0.1° cells
CHUNK_SIZE = 100
MAX_PARALLEL_REQUESTS = 4
TIMEOUT_SECONDS = 15
CACHE_SECONDS = 30 * 60
# Window starts 2 h before the current hour (a departure may be up to 1 h in the past)
# and runs Open-Meteo's maximum 384 h (16 days) ahead.
PAST_HOURS = 2
FORECAST_HOURS = 384
HOUR = timedelta(hours=1)
HOUR_SECONDS = 3600
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

# One session reuses TLS connections (about 1 s saved per request); its pool is sized for
# the parallel chunk requests. Sessions are safe to share for plain GETs like these.
_session = requests.Session()
_session.mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=MAX_PARALLEL_REQUESTS))

Cell = tuple[float, float]  # (lat, lon) of the cell centre, rounded to 0.1°


class WeatherUnavailable(Exception):
    """The forecast could not be fetched, or has no data for a requested place and hour."""


class WeatherBusy(WeatherUnavailable):
    """Open-Meteo answered HTTP 429: the request or daily limit was reached."""


@dataclass(frozen=True)
class HourlySeries:
    """One cell's hourly forecast. Index i is the hour start + i h (unix seconds, UTC)."""

    start: int
    wind_speed_mph: tuple[float | None, ...]
    wind_gust_mph: tuple[float | None, ...]
    rain_in_hr: tuple[float | None, ...]  # rain + showers
    snow_in_hr: tuple[float | None, ...]

    def sample(self, hour: int, cell: Cell) -> WeatherSample:
        index = (hour - self.start) // HOUR_SECONDS
        if not 0 <= index < len(self.wind_speed_mph):
            last = self.start + (len(self.wind_speed_mph) - 1) * HOUR_SECONDS
            raise WeatherUnavailable(
                f"No forecast for {_fmt(hour)} UTC at {_fmt_cell(cell)}: "
                f"the forecast covers {_fmt(self.start)} to {_fmt(last)} UTC."
            )
        values = {
            "wind speed": self.wind_speed_mph[index],
            "wind gusts": self.wind_gust_mph[index],
            "rain": self.rain_in_hr[index],
            "snowfall": self.snow_in_hr[index],
        }
        missing = [name for name, value in values.items() if value is None]
        if missing:
            raise WeatherUnavailable(
                f"Open-Meteo has no {', '.join(missing)} for {_fmt_cell(cell)} at {_fmt(hour)} UTC "
                "(often the far end of the forecast range)."
            )
        return WeatherSample(
            wind_speed_mph=values["wind speed"],
            wind_gust_mph=values["wind gusts"],
            rain_in_hr=values["rain"],
            snow_in_hr=values["snowfall"],
        )


# --- Public API -----------------------------------------------------------------


def cell_of(lat: float, lon: float) -> Cell:
    """The 0.1° cell containing a point (half-up rounding, so it doesn't depend on parity)."""
    return (_round_cell(lat), _round_cell(lon))


def forecast_hour(moment: datetime) -> int:
    """The forecast hour (unix seconds) whose value covers moment: the next whole hour, or
    moment itself when it is exactly on the hour."""
    if moment.tzinfo is None:
        raise ValueError("moment must be timezone-aware")
    hours, remainder = divmod(moment - EPOCH, HOUR)
    return (hours + (1 if remainder else 0)) * HOUR_SECONDS


def get_samples(points: Sequence[tuple[float, float, datetime]]) -> list[WeatherSample]:
    """A WeatherSample for each (lat, lon, eta), in order. One fetch per unique cell."""
    cells = [cell_of(lat, lon) for lat, lon, _ in points]
    series = _series_for(cells)
    return [series[cell].sample(forecast_hour(eta), cell) for cell, (_, _, eta) in zip(cells, points)]


def get_hourly_series(
    cells: Iterable[tuple[float, float]], start: datetime, hours: int
) -> dict[Cell, list[WeatherSample]]:
    """hours consecutive hourly samples per cell, from the forecast hour covering start.

    Points are rounded to cells, so the keys are cells. For the corridor heatmap.
    """
    if hours < 1:
        raise ValueError("hours must be at least 1")
    unique = list(dict.fromkeys(cell_of(lat, lon) for lat, lon in cells))
    series = _series_for(unique)
    first = forecast_hour(start)
    return {
        cell: [series[cell].sample(first + h * HOUR_SECONDS, cell) for h in range(hours)]
        for cell in unique
    }


# --- Fetching and caching ---------------------------------------------------------


def _now() -> datetime:
    return datetime.now(UTC)


def _cache_key(cell: Cell, current_hour: int) -> str:
    return f"weather:v1:{cell[0]:.1f},{cell[1]:.1f}:{current_hour}"


def _series_for(cells: Iterable[Cell]) -> dict[Cell, HourlySeries]:
    """Hourly series for each cell: cached ones from the cache, the rest from Open-Meteo."""
    current_hour = (_now() - EPOCH) // HOUR * HOUR_SECONDS
    keys = {cell: _cache_key(cell, current_hour) for cell in dict.fromkeys(cells)}
    cached = cache.get_many(list(keys.values()))
    found = {cell: cached[key] for cell, key in keys.items() if key in cached}
    missing = sorted(cell for cell in keys if cell not in found)
    if not missing:
        return found

    chunks = [missing[i : i + CHUNK_SIZE] for i in range(0, len(missing), CHUNK_SIZE)]
    if len(chunks) == 1:
        results = [_fetch_chunk(chunks[0])]
    else:
        with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL_REQUESTS, len(chunks))) as pool:
            results = list(pool.map(_fetch_chunk, chunks))  # re-raises the first failure

    for fetched in results:
        cache.set_many({keys[cell]: series for cell, series in fetched.items()}, CACHE_SECONDS)
        found.update(fetched)
    return found


def request_params(cells: Sequence[Cell]) -> dict[str, str]:
    return {
        "latitude": ",".join(f"{lat:.1f}" for lat, _ in cells),
        "longitude": ",".join(f"{lon:.1f}" for _, lon in cells),
        "hourly": ",".join(HOURLY_VARIABLES),
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "timezone": "GMT",
        "timeformat": "unixtime",
        "past_hours": str(PAST_HOURS),
        "forecast_hours": str(FORECAST_HOURS),
    }


def _fetch_chunk(cells: list[Cell]) -> dict[Cell, HourlySeries]:
    """One Open-Meteo request for up to CHUNK_SIZE cells."""
    try:
        response = _session.get(FORECAST_URL, params=request_params(cells), timeout=TIMEOUT_SECONDS)
    except requests.Timeout:
        raise WeatherUnavailable(f"Open-Meteo did not respond within {TIMEOUT_SECONDS} s") from None
    except requests.RequestException as exc:
        raise WeatherUnavailable(f"Could not reach Open-Meteo ({type(exc).__name__})") from None

    try:
        body: Any = response.json()
    except ValueError:
        body = None

    if not response.ok:
        logger.warning("Open-Meteo returned HTTP %s for %d locations", response.status_code, len(cells))
        reason = body.get("reason") if isinstance(body, dict) else None
        if response.status_code == 429:
            raise WeatherBusy("Open-Meteo rate limit reached; try again shortly")
        if reason:
            raise WeatherUnavailable(f"Open-Meteo rejected the request: {reason}")
        raise WeatherUnavailable(f"Open-Meteo returned HTTP {response.status_code}")

    if isinstance(body, dict):  # a single location comes back as an object, not a list
        body = [body]
    if not isinstance(body, list) or len(body) != len(cells):
        count = len(body) if isinstance(body, list) else 0
        raise WeatherUnavailable(f"Open-Meteo returned {count} locations for {len(cells)} requested")
    return {cell: parse_series(item) for cell, item in zip(cells, body)}


def parse_series(location: dict[str, Any]) -> HourlySeries:
    """Parse one location of an Open-Meteo response (timeformat=unixtime)."""
    try:
        hourly = location["hourly"]
        times = [int(t) for t in hourly["time"]]
        columns = {name: hourly[name] for name in HOURLY_VARIABLES}
    except (KeyError, TypeError, ValueError):
        raise WeatherUnavailable("Open-Meteo returned an unreadable forecast") from None
    if not times:
        raise WeatherUnavailable("Open-Meteo returned an empty forecast")
    if any(b - a != HOUR_SECONDS for a, b in zip(times, times[1:])):
        raise WeatherUnavailable("Open-Meteo returned a forecast that is not hourly")
    if any(not isinstance(values, list) or len(values) != len(times) for values in columns.values()):
        raise WeatherUnavailable("Open-Meteo returned forecast columns of the wrong length")

    # Open-Meteo's rain excludes convective showers; the risk rules need all liquid precipitation.
    rain = tuple(
        None if r is None or s is None else r + s for r, s in zip(columns["rain"], columns["showers"])
    )
    return HourlySeries(
        start=times[0],
        wind_speed_mph=tuple(columns["wind_speed_10m"]),
        wind_gust_mph=tuple(columns["wind_gusts_10m"]),
        rain_in_hr=rain,
        snow_in_hr=tuple(columns["snowfall"]),
    )


# --- Helpers ------------------------------------------------------------------------


def _round_cell(value: float) -> float:
    # value * 10 (not value / 0.1) keeps 41.85 at 418.5 instead of 418.4999...
    return math.floor(value * CELLS_PER_DEGREE + 0.5) / CELLS_PER_DEGREE + 0.0  # + 0.0: no -0.0


def _fmt(unix_seconds: int) -> str:
    return f"{datetime.fromtimestamp(unix_seconds, UTC):%Y-%m-%d %H:%M}"


def _fmt_cell(cell: Cell) -> str:
    return f"cell {cell[0]:.1f}, {cell[1]:.1f}"
