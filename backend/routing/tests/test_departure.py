from datetime import UTC, datetime, timedelta, timezone

import pytest

from routing.services.departure import InvalidDeparture, validate_departure

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
SECOND = timedelta(seconds=1)


@pytest.mark.parametrize(
    "depart",
    [
        NOW,
        NOW - timedelta(hours=1),  # earliest allowed
        NOW + timedelta(days=5),  # latest allowed
        NOW + timedelta(days=2),
    ],
)
def test_departures_inside_the_window(depart: datetime) -> None:
    assert validate_departure(depart, now=NOW) == depart


def test_more_than_an_hour_ago_is_rejected() -> None:
    with pytest.raises(InvalidDeparture, match="more than 1 hour in the past") as info:
        validate_departure(NOW - timedelta(hours=1) - SECOND, now=NOW)
    assert "2026-12-18 11:00 and 2026-12-23 12:00 UTC" in str(info.value)


def test_more_than_five_days_ahead_is_rejected() -> None:
    with pytest.raises(InvalidDeparture, match="more than 5 days ahead"):
        validate_departure(NOW + timedelta(days=5) + SECOND, now=NOW)


def test_naive_departure_is_rejected() -> None:
    with pytest.raises(InvalidDeparture, match="time zone"):
        validate_departure(datetime(2026, 12, 19, 6, 0), now=NOW)


def test_other_zones_are_compared_in_utc_and_returned_in_utc() -> None:
    eastern = timezone(timedelta(hours=-5))
    depart = datetime(2026, 12, 18, 6, 0, tzinfo=eastern)  # 11:00 UTC: exactly 1 h before NOW
    result = validate_departure(depart, now=NOW)
    assert result == depart
    assert result.utcoffset() == timedelta(0)


def test_invalid_departure_is_a_value_error() -> None:
    assert issubclass(InvalidDeparture, ValueError)
