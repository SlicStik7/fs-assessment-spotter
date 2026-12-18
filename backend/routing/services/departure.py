"""Departure time validation.

The departure must lie between 1 h ago and 5 days ahead, so the whole trip plus the
48 h heatmap stays inside Open-Meteo's 16-day forecast. Pure, no Django.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

MAX_PAST = timedelta(hours=1)
MAX_AHEAD = timedelta(days=5)


class InvalidDeparture(ValueError):
    """The departure time is missing a time zone or falls outside the allowed window."""


def validate_departure(depart_at: datetime, now: datetime | None = None) -> datetime:
    """Return depart_at in UTC, or raise InvalidDeparture with a message for the user."""
    if depart_at.tzinfo is None:
        raise InvalidDeparture("Departure time must include a time zone, e.g. 2026-12-19T06:00:00Z.")
    now = (now or datetime.now(UTC)).astimezone(UTC)
    earliest, latest = now - MAX_PAST, now + MAX_AHEAD
    window = f"Choose a time between {earliest:%Y-%m-%d %H:%M} and {latest:%Y-%m-%d %H:%M} UTC."
    if depart_at < earliest:
        raise InvalidDeparture(f"Departure time is more than 1 hour in the past. {window}")
    if depart_at > latest:
        raise InvalidDeparture(
            "Departure time is more than 5 days ahead, so the weather forecast could not "
            f"cover the whole trip. {window}"
        )
    return depart_at.astimezone(UTC)
