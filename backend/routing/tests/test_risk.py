import pytest

from routing.services.risk import (
    ALL_NO_TRAVEL_WARNING,
    CheckpointRisk,
    RiskLevel,
    RouteOption,
    RouteRiskSummary,
    WeatherSample,
    apply_load_rules,
    classify_checkpoint,
    classify_rain,
    classify_snow,
    classify_wind,
    rank_routes,
    select_wind,
    summarize_route,
)

L = RiskLevel


# --- Thresholds ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("mph", "expected"),
    [
        (0, L.LOW),
        (24.9, L.LOW),
        (25, L.MODERATE),
        (34.9, L.MODERATE),
        (35, L.HIGH),
        (44.9, L.HIGH),
        (45, L.SEVERE),
        (54.9, L.SEVERE),
        (55, L.NO_TRAVEL),
    ],
)
def test_classify_wind_edges(mph: float, expected: RiskLevel) -> None:
    assert classify_wind(mph) == expected


@pytest.mark.parametrize(
    ("in_hr", "expected"),
    [
        (0, L.LOW),
        (0.099, L.LOW),
        (0.10, L.MODERATE),
        (0.249, L.MODERATE),
        (0.25, L.HIGH),
        (0.499, L.HIGH),
        (0.50, L.SEVERE),
        (1.00, L.SEVERE),
        (1.001, L.NO_TRAVEL),
    ],
)
def test_classify_rain_edges(in_hr: float, expected: RiskLevel) -> None:
    assert classify_rain(in_hr) == expected


@pytest.mark.parametrize(
    ("in_hr", "expected"),
    [
        (0, L.LOW),
        (0.49, L.LOW),
        (0.5, L.MODERATE),
        (0.99, L.MODERATE),
        (1.0, L.HIGH),
        (1.99, L.HIGH),
        (2.0, L.SEVERE),
        (3.0, L.SEVERE),
        (3.01, L.NO_TRAVEL),
    ],
)
def test_classify_snow_edges(in_hr: float, expected: RiskLevel) -> None:
    assert classify_snow(in_hr) == expected


@pytest.mark.parametrize("classify", [classify_wind, classify_rain, classify_snow])
@pytest.mark.parametrize("bad", [-0.1, float("nan"), float("inf")])
def test_classifiers_reject_invalid_values(classify, bad: float) -> None:
    with pytest.raises(ValueError):
        classify(bad)


def test_labels() -> None:
    assert [level.label for level in RiskLevel] == ["Low", "Moderate", "High", "Severe", "No Travel"]


# --- Load rules ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("mph", "load_lb", "expected"),
    [
        (45, 30_000, L.SEVERE),  # exactly 30,000 lb does not trigger
        (45, 30_001, L.NO_TRAVEL),
        (54.9, 30_001, L.NO_TRAVEL),
        (44.9, 30_001, L.HIGH),  # below the 45 mph band
        (35, 40_000, L.HIGH),  # exactly 40,000 lb does not trigger
        (35, 40_001, L.SEVERE),
        (44.9, 40_001, L.SEVERE),
        (34.9, 80_000, L.MODERATE),  # below the 35 mph band
        (55, 1_000, L.NO_TRAVEL),  # any load
        (55, 0, L.NO_TRAVEL),
    ],
)
def test_load_rules(mph: float, load_lb: float, expected: RiskLevel) -> None:
    assert apply_load_rules(mph, load_lb, classify_wind(mph)) == expected


@pytest.mark.parametrize("level", list(RiskLevel))
@pytest.mark.parametrize(("mph", "load_lb"), [(10, 0), (36, 45_000), (50, 35_000)])
def test_load_rules_never_lower_a_level(mph: float, load_lb: float, level: RiskLevel) -> None:
    assert apply_load_rules(mph, load_lb, level) >= level


def test_load_rules_reject_negative_load() -> None:
    with pytest.raises(ValueError):
        apply_load_rules(40, -1, L.HIGH)


# --- Wind metric and checkpoints ----------------------------------------------


def sample(wind: float = 0, gust: float = 0, rain: float = 0, snow: float = 0) -> WeatherSample:
    return WeatherSample(wind_speed_mph=wind, wind_gust_mph=gust, rain_in_hr=rain, snow_in_hr=snow)


def test_select_wind_both_metrics() -> None:
    s = sample(wind=20, gust=50)
    assert select_wind(s, "gusts") == 50
    assert select_wind(s, "sustained") == 20


def test_select_wind_rejects_unknown_metric() -> None:
    with pytest.raises(ValueError):
        select_wind(sample(), "average")  # type: ignore[arg-type]


def test_wind_metric_changes_classification() -> None:
    s = sample(wind=20, gust=50)
    assert classify_checkpoint(s, 10_000, "gusts").level == L.SEVERE
    sustained = classify_checkpoint(s, 10_000, "sustained")
    assert sustained.level == L.LOW
    assert sustained.reasons == []


def test_all_low_checkpoint_has_no_drivers_or_reasons() -> None:
    risk = classify_checkpoint(sample(wind=10, gust=20, rain=0.05, snow=0.1), 80_000, "gusts")
    assert risk.level == L.LOW
    assert risk.drivers == []
    assert risk.reasons == []


@pytest.mark.parametrize(
    ("s", "level", "drivers"),
    [
        (sample(gust=30, rain=0.3, snow=0.6), L.HIGH, ["rain"]),
        (sample(gust=40, rain=0.1, snow=2.5), L.SEVERE, ["snow"]),
        (sample(gust=50, rain=0.6, snow=0), L.SEVERE, ["wind", "rain"]),
        (sample(gust=30, rain=1.2, snow=3.5), L.NO_TRAVEL, ["rain", "snow"]),
    ],
)
def test_checkpoint_is_worst_of_factors(
    s: WeatherSample, level: RiskLevel, drivers: list[str]
) -> None:
    risk = classify_checkpoint(s, 10_000, "gusts")
    assert risk.level == level
    assert risk.level == max(risk.wind_level, risk.rain_level, risk.snow_level)
    assert risk.drivers == drivers


def test_load_rule_sets_level_and_reason() -> None:
    risk = classify_checkpoint(sample(gust=47, snow=1.4), 35_000, "gusts")
    assert risk.level == L.NO_TRAVEL
    assert risk.wind_level == L.NO_TRAVEL
    assert risk.drivers == ["wind"]
    assert risk.reasons == [
        "Gusts 47 mph + 35,000 lb load → No Travel",
        "Snow 1.4 in/hr → High",
    ]


def test_reasons_are_worst_first() -> None:
    risk = classify_checkpoint(sample(wind=26, gust=60, rain=0.3), 10_000, "sustained")
    assert risk.reasons == ["Rain 0.3 in/hr → High", "Wind 26 mph → Moderate"]


# --- Route summary ------------------------------------------------------------


def cp(level: RiskLevel) -> CheckpointRisk:
    return CheckpointRisk(
        level=level, wind_level=level, rain_level=L.LOW, snow_level=L.LOW, drivers=[], reasons=[]
    )


def test_segments_take_the_worse_endpoint() -> None:
    summary = summarize_route([(0, cp(L.LOW)), (10, cp(L.HIGH)), (25, cp(L.LOW)), (50, cp(L.SEVERE))])
    assert summary.miles_by_level == {
        L.LOW: 0,
        L.MODERATE: 0,
        L.HIGH: 25,  # 0–10 and 10–25 both touch the HIGH checkpoint
        L.SEVERE: 25,
        L.NO_TRAVEL: 0,
    }
    assert summary.total_miles == 50
    assert summary.high_miles == 25
    assert summary.severe_miles == 25
    assert summary.max_level == L.SEVERE
    assert not summary.has_no_travel


def test_miles_by_level_add_up_to_total() -> None:
    distances = [0, 10.3, 20.7, 31.1, 44.9, 50.2]
    levels = [L.LOW, L.MODERATE, L.LOW, L.HIGH, L.NO_TRAVEL, L.LOW]
    summary = summarize_route(list(zip(distances, map(cp, levels))))
    assert sum(summary.miles_by_level.values()) == pytest.approx(summary.total_miles)
    assert summary.total_miles == pytest.approx(50.2)
    assert set(summary.miles_by_level) == set(RiskLevel)


def test_weighted_average_risk() -> None:
    # 0–10 LOW (10 mi at 0), 10–40 MODERATE (30 mi at 1), 40–50 SEVERE (10 mi at 3).
    summary = summarize_route(
        [(0, cp(L.LOW)), (10, cp(L.LOW)), (40, cp(L.MODERATE)), (50, cp(L.SEVERE))]
    )
    # The 10–40 segment takes MODERATE; 40–50 takes SEVERE.
    assert summary.avg_risk == pytest.approx((0 * 10 + 1 * 30 + 3 * 10) / 50)


def test_no_travel_miles_count_as_severe_or_worse() -> None:
    summary = summarize_route([(0, cp(L.SEVERE)), (10, cp(L.SEVERE)), (30, cp(L.NO_TRAVEL))])
    assert summary.miles_by_level[L.SEVERE] == 10
    assert summary.miles_by_level[L.NO_TRAVEL] == 20
    assert summary.severe_miles == 30
    assert summary.has_no_travel


def test_single_checkpoint_route() -> None:
    summary = summarize_route([(0, cp(L.HIGH))])
    assert summary.total_miles == 0
    assert summary.avg_risk == 2
    assert summary.max_level == L.HIGH


@pytest.mark.parametrize(
    "checkpoints",
    [[], [(10, cp(L.LOW)), (5, cp(L.LOW))], [(-1, cp(L.LOW)), (5, cp(L.LOW))]],
)
def test_summarize_route_rejects_bad_input(checkpoints) -> None:
    with pytest.raises(ValueError):
        summarize_route(checkpoints)


# --- Ranking ------------------------------------------------------------------


def route(
    route_id: str,
    *,
    severe: float = 0,
    high: float = 0,
    avg: float = 0.5,
    no_travel: bool = False,
    minutes: float = 600,
) -> RouteOption:
    summary = RouteRiskSummary(
        total_miles=500,
        miles_by_level={level: 0.0 for level in RiskLevel},  # not used by ranking
        severe_miles=severe,
        high_miles=high,
        avg_risk=avg,
        has_no_travel=no_travel,
        max_level=L.NO_TRAVEL if no_travel else L.LOW,
    )
    return RouteOption(route_id=route_id, summary=summary, duration_seconds=minutes * 60)


def ids(routes: list[RouteOption]) -> list[str]:
    return [r.route_id for r in routes]


def test_no_travel_ranks_last_before_any_other_criterion() -> None:
    ranking = rank_routes(
        [route("a", no_travel=True, minutes=300), route("b", severe=40, high=90, avg=2.5)]
    )
    assert ranking.recommended_id == "b"
    assert ranking.explanation == "Avoids No Travel conditions; the runner-up crosses them"
    assert ranking.travel_advised
    assert ranking.warning is None


def test_fewest_severe_miles_wins() -> None:
    ranking = rank_routes([route("a", severe=18, minutes=500), route("b", severe=0, high=60)])
    assert ranking.recommended_id == "b"
    assert ranking.explanation == "Fewest severe miles (0 vs 18)"


def test_fewest_high_miles_breaks_severe_tie() -> None:
    ranking = rank_routes([route("a", severe=5, high=30, avg=0.1), route("b", severe=5, high=12)])
    assert ranking.recommended_id == "b"
    assert ranking.explanation == "Same severe miles; fewest high miles (12 vs 30)"


def test_lower_average_risk_breaks_mileage_tie() -> None:
    ranking = rank_routes([route("a", avg=0.8, minutes=500), route("b", avg=0.42)])
    assert ranking.recommended_id == "b"
    assert ranking.explanation == "Same severe and high miles; lower average risk (0.42 vs 0.80)"


def test_shortest_duration_breaks_risk_tie() -> None:
    ranking = rank_routes([route("a", minutes=622), route("b", minutes=600)])
    assert ranking.recommended_id == "b"
    assert ranking.explanation == "Same risk profile; fastest by 22 min"


def test_tiny_mileage_differences_do_not_decide() -> None:
    # 10.2 and 10.4 severe miles both round to 10, so duration decides.
    ranking = rank_routes([route("a", severe=10.2, minutes=700), route("b", severe=10.4)])
    assert ranking.recommended_id == "b"
    assert ranking.explanation == "Same risk profile; fastest by 100 min"


def test_ranked_order_covers_every_route() -> None:
    routes = [route("slow", minutes=900), route("severe", severe=20), route("fast", minutes=500)]
    assert ids(rank_routes(routes).ranked) == ["fast", "slow", "severe"]


def test_full_tie_keeps_input_order() -> None:
    ranking = rank_routes([route("first"), route("second")])
    assert ranking.recommended_id == "first"
    assert ranking.explanation == (
        "Tied with the runner-up on every criterion; kept the routing API's order"
    )


def test_all_routes_no_travel_still_ranks_but_advises_against_travel() -> None:
    ranking = rank_routes(
        [route("a", no_travel=True, severe=80), route("b", no_travel=True, severe=20)]
    )
    assert ranking.recommended_id == "b"
    assert ranking.explanation == "Fewest severe miles (20 vs 80)"
    assert not ranking.travel_advised
    assert ranking.warning == ALL_NO_TRAVEL_WARNING
    assert ranking.warning == "All routes cross No Travel conditions — consider delaying departure."


def test_single_route() -> None:
    ranking = rank_routes([route("only")])
    assert ranking.recommended_id == "only"
    assert ranking.explanation == "Only one route available"


def test_rank_routes_rejects_empty_input() -> None:
    with pytest.raises(ValueError):
        rank_routes([])
