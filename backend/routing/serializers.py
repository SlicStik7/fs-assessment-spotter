from rest_framework import serializers

from .services.geocoding import MAX_QUERY_LENGTH, MIN_QUERY_LENGTH, normalize_query


class GeocodeQuerySerializer(serializers.Serializer):
    q = serializers.CharField(max_length=MAX_QUERY_LENGTH)

    def validate_q(self, value: str) -> str:
        # Count what we actually send to Mapbox, after collapsing whitespace and semicolons.
        if len(normalize_query(value)) < MIN_QUERY_LENGTH:
            raise serializers.ValidationError(
                f"Enter at least {MIN_QUERY_LENGTH} characters."
            )
        return value


class PlaceSerializer(serializers.Serializer):
    name = serializers.CharField()
    full_address = serializers.CharField()
    lat = serializers.FloatField()
    lon = serializers.FloatField()
