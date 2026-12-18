"""Request validation. Error messages are user-facing: api_errors shows them as they are."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

from rest_framework import serializers

from .services.checkpoints import VALID_INTERVALS_MILES
from .services.departure import InvalidDeparture, validate_departure
from .services.geocoding import MAX_QUERY_LENGTH, MIN_QUERY_LENGTH, normalize_query
from .services.plan import PlaceInput, PlanRequest

MAX_LOAD_LB = 80_000
MAX_CORRIDOR_LINES = 5
MAX_CORRIDOR_POINTS = 3_000


def _check_query(value: str) -> str:
    # Count what we actually send to Mapbox, after collapsing whitespace and semicolons.
    if len(normalize_query(value)) < MIN_QUERY_LENGTH:
        raise serializers.ValidationError(f"Enter at least {MIN_QUERY_LENGTH} characters.")
    return value


class GeocodeQuerySerializer(serializers.Serializer):
    q = serializers.CharField(max_length=MAX_QUERY_LENGTH)

    def validate_q(self, value: str) -> str:
        return _check_query(value)


class PlaceSerializer(serializers.Serializer):
    name = serializers.CharField()
    full_address = serializers.CharField()
    lat = serializers.FloatField()
    lon = serializers.FloatField()


# --- Shared fields -------------------------------------------------------------------


class AwareDateTimeField(serializers.Field):
    """ISO 8601 date and time that must carry a UTC offset ("Z" or "+hh:mm")."""

    default_error_messages = {
        "invalid": "Enter an ISO 8601 date and time, e.g. 2026-12-19T06:00:00Z.",
        "naive": "Departure time must include a UTC offset, e.g. 2026-12-19T06:00:00Z or 2026-12-19T00:00:00-06:00.",
    }

    def to_internal_value(self, data: Any) -> datetime:
        if not isinstance(data, str):
            self.fail("invalid")
        try:
            value = datetime.fromisoformat(data.strip())
        except ValueError:
            self.fail("invalid")
        if value.tzinfo is None:
            self.fail("naive")
        return value

    def to_representation(self, value: datetime) -> str:
        return value.isoformat()


def validate_depart_at(value: datetime) -> datetime:
    try:
        return validate_departure(value)
    except InvalidDeparture as exc:
        raise serializers.ValidationError(str(exc)) from None


def load_field() -> serializers.IntegerField:
    message = f"Load weight must be a whole number of pounds from 1 to {MAX_LOAD_LB:,}."
    return serializers.IntegerField(
        min_value=1,
        max_value=MAX_LOAD_LB,
        error_messages={"invalid": message, "min_value": message, "max_value": message, "max_string_length": message},
    )


# --- POST /api/plan/ ---------------------------------------------------------------


class PlaceInputSerializer(serializers.Serializer):
    """{lat, lon, name} from autocomplete, or {query} as free text."""

    lat = serializers.FloatField(required=False, min_value=-90, max_value=90)
    lon = serializers.FloatField(required=False, min_value=-180, max_value=180)
    name = serializers.CharField(required=False, allow_blank=True, max_length=MAX_QUERY_LENGTH)
    query = serializers.CharField(required=False, max_length=MAX_QUERY_LENGTH)

    def validate_query(self, value: str) -> str:
        return _check_query(value)

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        has_coordinates = "lat" in data or "lon" in data
        if "query" in data and has_coordinates:
            raise serializers.ValidationError("Give either lat and lon, or a query, not both.")
        if "query" not in data:
            if "lat" not in data or "lon" not in data:
                raise serializers.ValidationError("Give lat and lon, or a query.")
            if not (math.isfinite(data["lat"]) and math.isfinite(data["lon"])):
                raise serializers.ValidationError("lat and lon must be finite numbers.")
        return data


class PlanRequestSerializer(serializers.Serializer):
    origin = PlaceInputSerializer()
    destination = PlaceInputSerializer()
    depart_at = AwareDateTimeField()
    load_lb = load_field()
    interval_miles = serializers.ChoiceField(
        choices=VALID_INTERVALS_MILES,
        default=25,
        error_messages={"invalid_choice": "Checkpoint interval must be 10, 25 or 50 miles."},
    )
    apply_hos = serializers.BooleanField(default=True)

    def validate_depart_at(self, value: datetime) -> datetime:
        return validate_depart_at(value)

    def to_plan_request(self) -> PlanRequest:
        data = self.validated_data
        return PlanRequest(
            origin=PlaceInput(**data["origin"]),
            destination=PlaceInput(**data["destination"]),
            depart_at=data["depart_at"],
            load_lb=data["load_lb"],
            interval_miles=int(data["interval_miles"]),
            apply_hos=data["apply_hos"],
        )


# --- POST /api/heatmap/ ------------------------------------------------------------


class CorridorField(serializers.Field):
    """A list of polylines of [lon, lat] pairs, as the plan response's corridor gives them.

    Hand-written rather than nested ListFields: it validates thousands of numbers quickly.
    """

    default_error_messages = {
        "invalid": "Corridor must be a list of lines, each a list of [lon, lat] points.",
        "empty": "Corridor needs at least one point.",
        "too_large": (
            f"Corridor is too large (at most {MAX_CORRIDOR_LINES} lines and {MAX_CORRIDOR_POINTS:,} points)."
        ),
        "out_of_range": "Corridor points must be [lon, lat] with lon -180 to 180 and lat -90 to 90.",
    }

    def to_internal_value(self, data: Any) -> list[list[tuple[float, float]]]:
        if not isinstance(data, list) or not all(isinstance(line, list) for line in data):
            self.fail("invalid")
        if len(data) > MAX_CORRIDOR_LINES or sum(len(line) for line in data) > MAX_CORRIDOR_POINTS:
            self.fail("too_large")
        lines: list[list[tuple[float, float]]] = []
        for line in data:
            points = []
            for point in line:
                if (
                    not isinstance(point, list)
                    or len(point) != 2
                    or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in point)
                ):
                    self.fail("invalid")
                lon, lat = float(point[0]), float(point[1])
                if not (math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90):
                    self.fail("out_of_range")
                points.append((lon, lat))
            if points:
                lines.append(points)
        if not lines:
            self.fail("empty")
        return lines

    def to_representation(self, value: Any) -> Any:
        return value


class HeatmapRequestSerializer(serializers.Serializer):
    corridor = CorridorField()
    depart_at = AwareDateTimeField()
    load_lb = load_field()

    def validate_depart_at(self, value: datetime) -> datetime:
        return validate_depart_at(value)
