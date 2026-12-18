"""Weather risk engine: classify checkpoints, summarize routes, rank routes.

Pure Python with no Django imports, so it stays fast to test. The thresholds and
rules come from the brief and the risk decisions in CLAUDE.md: change them there first.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum
from typing import Literal

WindMetric = Literal["gusts", "sustained"]
Factor = Literal["wind", "rain", "snow"]

# Load rules use strictly-greater-than: exactly 30,000 / 40,000 lb does not trigger them.
NO_TRAVEL_LOAD_LB = 30_000
SEVERE_LOAD_LB = 40_000

ALL_NO_TRAVEL_WARNING = "All routes cross No Travel conditions — consider delaying departure."


class RiskLevel(IntEnum):
    """Risk levels. A larger value is more dangerous, so levels compare and average as numbers."""

    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        """Human-readable name for the UI."""
        return _LABELS[self]


_LABELS: dict[RiskLevel, str] = {
    RiskLevel.LOW: "Low",
    RiskLevel.MODERATE: "Moderate",
    RiskLevel.HIGH: "High",
    RiskLevel.SEVERE: "Severe",
    RiskLevel.NO_TRAVEL: "No Travel",
}


# --- Checkpoint classification ------------------------------------------------


@dataclass(frozen=True)
class WeatherSample:
    """Forecast conditions at one checkpoint at the truck's estimated arrival hour."""

    wind_speed_mph: float
    wind_gust_mph: float
    rain_in_hr: float
    snow_in_hr: float


@dataclass(frozen=True)
class CheckpointRisk:
    """Risk at one checkpoint.

    wind_level already includes the load rules. drivers names the factor(s) whose level
    equals the final level (empty when the level is LOW). reasons has one short string per
    factor above LOW, worst first.
    """

    level: RiskLevel
    wind_level: RiskLevel
    rain_level: RiskLevel
    snow_level: RiskLevel
    drivers: list[Factor]
    reasons: list[str]


def select_wind(sample: WeatherSample, metric: WindMetric) -> float:
    """Return the wind value the risk rules use.

    "gusts" uses the higher of gust and steady wind: Open-Meteo gives gusts as the preceding
    hour's maximum but steady wind at the hour itself, so a gust can come out lower than the
    steady wind. A gust is never weaker than the wind it rides on.
    """
    if metric == "gusts":
        return max(sample.wind_gust_mph, sample.wind_speed_mph)
    if metric == "sustained":
        return sample.wind_speed_mph
    raise ValueError(f"Unknown wind metric: {metric!r}")


def classify_wind(mph: float) -> RiskLevel:
    """Wind bands: <25 / 25–<35 / 35–<45 / 45–<55 / ≥55 mph."""
    _require_non_negative("wind", mph)
    if mph >= 55:
        return RiskLevel.NO_TRAVEL
    if mph >= 45:
        return RiskLevel.SEVERE
    if mph >= 35:
        return RiskLevel.HIGH
    if mph >= 25:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def classify_rain(in_hr: float) -> RiskLevel:
    """Rain bands: <0.10 / 0.10–<0.25 / 0.25–<0.50 / 0.50–1.00 / >1.00 in/hr."""
    _require_non_negative("rain", in_hr)
    if in_hr > 1.00:
        return RiskLevel.NO_TRAVEL
    if in_hr >= 0.50:
        return RiskLevel.SEVERE
    if in_hr >= 0.25:
        return RiskLevel.HIGH
    if in_hr >= 0.10:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def classify_snow(in_hr: float) -> RiskLevel:
    """Snow bands: <0.5 / 0.5–<1.0 / 1.0–<2.0 / 2.0–3.0 / >3.0 in/hr."""
    _require_non_negative("snow", in_hr)
    if in_hr > 3.0:
        return RiskLevel.NO_TRAVEL
    if in_hr >= 2.0:
        return RiskLevel.SEVERE
    if in_hr >= 1.0:
        return RiskLevel.HIGH
    if in_hr >= 0.5:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def apply_load_rules(wind_mph: float, load_lb: float, wind_level: RiskLevel) -> RiskLevel:
    """Raise the wind level for heavy loads. Never lowers it.

    ≥55 mph → NO_TRAVEL for any load; 45–<55 mph with >30,000 lb → NO_TRAVEL;
    35–<45 mph with >40,000 lb → SEVERE.
    """
    _require_non_negative("wind", wind_mph)
    _require_non_negative("load", load_lb)
    if wind_mph >= 55:
        rule_level = RiskLevel.NO_TRAVEL
    elif wind_mph >= 45 and load_lb > NO_TRAVEL_LOAD_LB:
        rule_level = RiskLevel.NO_TRAVEL
    elif wind_mph >= 35 and load_lb > SEVERE_LOAD_LB:
        rule_level = RiskLevel.SEVERE
    else:
        rule_level = RiskLevel.LOW
    return max(wind_level, rule_level)


def classify_checkpoint(
    sample: WeatherSample, load_lb: float, wind_metric: WindMetric
) -> CheckpointRisk:
    """Classify one checkpoint: the worst of wind (after load rules), rain and snow."""
    wind_mph = select_wind(sample, wind_metric)
    base_wind_level = classify_wind(wind_mph)
    wind_level = apply_load_rules(wind_mph, load_lb, base_wind_level)
    rain_level = classify_rain(sample.rain_in_hr)
    snow_level = classify_snow(sample.snow_in_hr)

    factors: list[tuple[Factor, RiskLevel, str]] = [
        ("wind", wind_level, _wind_reason(wind_metric, wind_mph, load_lb, base_wind_level, wind_level)),
        ("rain", rain_level, f"Rain {_num(sample.rain_in_hr)} in/hr → {rain_level.label}"),
        ("snow", snow_level, f"Snow {_num(sample.snow_in_hr)} in/hr → {snow_level.label}"),
    ]
    level = max(factor_level for _, factor_level, _ in factors)
    raised = [f for f in factors if f[1] > RiskLevel.LOW]
    # sorted() is stable, so equal levels keep the wind, rain, snow order.
    raised.sort(key=lambda f: f[1], reverse=True)

    return CheckpointRisk(
        level=level,
        wind_level=wind_level,
        rain_level=rain_level,
        snow_level=snow_level,
        drivers=[name for name, factor_level, _ in raised if factor_level == level],
        reasons=[reason for _, _, reason in raised],
    )


def _wind_reason(
    metric: WindMetric, mph: float, load_lb: float, base: RiskLevel, final: RiskLevel
) -> str:
    label = "Gusts" if metric == "gusts" else "Wind"
    if final > base:
        return f"{label} {_num(mph)} mph + {load_lb:,.0f} lb load → {final.label}"
    return f"{label} {_num(mph)} mph → {final.label}"


def _num(value: float) -> str:
    """Format a measurement with at most two decimals and no trailing zeros."""
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _require_non_negative(name: str, value: float) -> None:
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a finite, non-negative number, got {value!r}")


# --- Continuous score (heatmap) ----------------------------------------------

# Lower edges of MODERATE, HIGH, SEVERE and NO_TRAVEL; they match the classifiers above.
WIND_BAND_EDGES = (25.0, 35.0, 45.0, 55.0)
RAIN_BAND_EDGES = (0.10, 0.25, 0.50, 1.00)
SNOW_BAND_EDGES = (0.5, 1.0, 2.0, 3.0)
# A score stays below the next level, so floor(score) is always the level.
MAX_BAND_FRACTION = 0.99


def band_fraction(value: float, level: RiskLevel, edges: tuple[float, float, float, float]) -> float:
    """How far value is through its level's band, 0 to 0.99. NO_TRAVEL has no band: 0."""
    if level == RiskLevel.NO_TRAVEL:
        return 0.0
    lower = 0.0 if level == RiskLevel.LOW else edges[level - 1]
    upper = edges[level]
    return min(max((value - lower) / (upper - lower), 0.0), MAX_BAND_FRACTION)


def risk_score(sample: WeatherSample, load_lb: float, wind_metric: WindMetric) -> tuple[float, RiskLevel]:
    """A continuous score from 0.0 to 4.0, and the level, for a smooth heatmap.

    Per factor: its level plus the fraction of the way through the band its value falls in
    (25 mph gusts -> 1.0, 30 mph -> 1.5). A load rule raises the level but keeps the
    fraction (40 mph with > 40,000 lb -> 3.5). NO_TRAVEL is 4.0. The worst factor wins.
    """
    wind_mph = select_wind(sample, wind_metric)
    base_wind = classify_wind(wind_mph)
    wind_level = apply_load_rules(wind_mph, load_lb, base_wind)
    rain_level = classify_rain(sample.rain_in_hr)
    snow_level = classify_snow(sample.snow_in_hr)
    scores = (
        _score(wind_level, band_fraction(wind_mph, base_wind, WIND_BAND_EDGES)),
        _score(rain_level, band_fraction(sample.rain_in_hr, rain_level, RAIN_BAND_EDGES)),
        _score(snow_level, band_fraction(sample.snow_in_hr, snow_level, SNOW_BAND_EDGES)),
    )
    return max(scores), max(wind_level, rain_level, snow_level)


def _score(level: RiskLevel, fraction: float) -> float:
    return 4.0 if level == RiskLevel.NO_TRAVEL else level + fraction


# --- Route summary -----------------------------------------------------------


@dataclass(frozen=True)
class RouteRiskSummary:
    """Mileage at each risk level along one route.

    severe_miles counts Severe *and* No Travel miles ("Severe or worse"), so No Travel
    miles never make a route look better on the severe-miles criterion.
    """

    total_miles: float
    miles_by_level: dict[RiskLevel, float]
    severe_miles: float
    high_miles: float
    avg_risk: float
    has_no_travel: bool
    max_level: RiskLevel


def summarize_route(checkpoints: Sequence[tuple[float, CheckpointRisk]]) -> RouteRiskSummary:
    """Summarize ordered (distance_from_start_miles, risk) checkpoints.

    Each segment between consecutive checkpoints takes the worse of its two endpoint levels.
    Include the origin and destination as checkpoints so the whole route is covered.
    """
    if not checkpoints:
        raise ValueError("A route needs at least one checkpoint")
    for distance, _ in checkpoints:
        _require_non_negative("distance", distance)

    miles_by_level = {level: 0.0 for level in RiskLevel}
    for (start, start_risk), (end, end_risk) in zip(checkpoints, checkpoints[1:]):
        if end < start:
            raise ValueError("Checkpoints must be ordered by distance from start")
        miles_by_level[max(start_risk.level, end_risk.level)] += end - start

    total_miles = sum(miles_by_level.values())
    max_level = max(risk.level for _, risk in checkpoints)
    if total_miles > 0:
        avg_risk = sum(level * miles for level, miles in miles_by_level.items()) / total_miles
    else:
        avg_risk = float(max_level)

    return RouteRiskSummary(
        total_miles=total_miles,
        miles_by_level=miles_by_level,
        severe_miles=miles_by_level[RiskLevel.SEVERE] + miles_by_level[RiskLevel.NO_TRAVEL],
        high_miles=miles_by_level[RiskLevel.HIGH],
        avg_risk=avg_risk,
        has_no_travel=max_level == RiskLevel.NO_TRAVEL,
        max_level=max_level,
    )


# --- Ranking -----------------------------------------------------------------


@dataclass(frozen=True)
class RouteOption:
    """One candidate route to rank."""

    route_id: str
    summary: RouteRiskSummary
    duration_seconds: float


@dataclass(frozen=True)
class RouteRanking:
    """Routes best first, the recommendation and why it won."""

    ranked: list[RouteOption]
    recommended_id: str
    explanation: str
    travel_advised: bool
    warning: str | None


RankingKey = tuple[bool, int, int, float, float]


def ranking_key(option: RouteOption) -> RankingKey:
    """Sort key from CLAUDE.md; lower is better.

    Miles are rounded to whole miles and the average to 2 decimals, so float noise
    never decides the winner.
    """
    summary = option.summary
    return (
        summary.has_no_travel,
        round(summary.severe_miles),
        round(summary.high_miles),
        round(summary.avg_risk, 2),
        option.duration_seconds,
    )


def rank_routes(routes: Sequence[RouteOption]) -> RouteRanking:
    """Order routes best first and recommend the first.

    Ties on every key keep the input (routing API) order.
    """
    if not routes:
        raise ValueError("No routes to rank")
    ranked = sorted(routes, key=ranking_key)
    winner = ranked[0]
    explanation = explain_choice(winner, ranked[1]) if len(ranked) > 1 else "Only one route available"
    travel_advised = not all(route.summary.has_no_travel for route in routes)
    return RouteRanking(
        ranked=ranked,
        recommended_id=winner.route_id,
        explanation=explanation,
        travel_advised=travel_advised,
        warning=None if travel_advised else ALL_NO_TRAVEL_WARNING,
    )


def explain_choice(winner: RouteOption, runner_up: RouteOption) -> str:
    """One line on why the winner beat the runner-up, from the first key where they differ."""
    w, r = ranking_key(winner), ranking_key(runner_up)
    if w[0] != r[0]:
        return "Avoids No Travel conditions; the runner-up crosses them"
    if w[1] != r[1]:
        return f"Fewest severe miles ({w[1]} vs {r[1]})"
    if w[2] != r[2]:
        return f"Same severe miles; fewest high miles ({w[2]} vs {r[2]})"
    if w[3] != r[3]:
        return f"Same severe and high miles; lower average risk ({w[3]:.2f} vs {r[3]:.2f})"
    if w[4] != r[4]:
        minutes = round((r[4] - w[4]) / 60)
        faster = f"by {minutes} min" if minutes >= 1 else "by under a minute"
        return f"Same risk profile; fastest {faster}"
    return "Tied with the runner-up on every criterion; kept the routing API's order"
