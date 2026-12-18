"""Manual check against live Mapbox: python manage.py try_routes "Chicago, IL" "Denver, CO" --load 35000"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from routing.services.directions import get_route_options, gross_weight_tons
from routing.services.geo import LatLon
from routing.services.geocoding import find_place
from routing.services.mapbox import MapboxError


class Command(BaseCommand):
    help = "Geocode two places and print the route options Mapbox gives for a truck."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("origin")
        parser.add_argument("destination")
        parser.add_argument("--load", type=float, default=35_000, help="Load weight in lb")
        parser.add_argument(
            "--depart", type=datetime.fromisoformat, help="ISO 8601 departure time (default: now, UTC)"
        )

    def handle(self, *args: Any, **options: Any) -> None:
        depart_at: datetime = options["depart"] or datetime.now(UTC)
        if depart_at.tzinfo is None:
            depart_at = depart_at.replace(tzinfo=UTC)
        load_lb: float = options["load"]

        try:
            origin = find_place(options["origin"])
            destination = find_place(options["destination"])
            result = get_route_options(
                LatLon(origin.lat, origin.lon), LatLon(destination.lat, destination.lon), depart_at, load_lb
            )
        except MapboxError as exc:
            raise CommandError(f"{type(exc).__name__}: {exc}") from None

        self.stdout.write(f"Origin:      {origin.full_address} ({origin.lat:.4f}, {origin.lon:.4f})")
        self.stdout.write(f"Destination: {destination.full_address} ({destination.lat:.4f}, {destination.lon:.4f})")
        self.stdout.write(
            f"Load {load_lb:,.0f} lb, gross {gross_weight_tons(load_lb):.1f} t, "
            f"depart {depart_at:%Y-%m-%d %H:%M %Z}"
        )
        self.stdout.write("")
        self.stdout.write(f"{'id':<3}{'label':<34}{'source':<14}{'miles':>8}{'duration':>11}{'points':>8}")
        for route in result.routes:
            hours, minutes = divmod(round(route.duration_seconds / 60), 60)
            self.stdout.write(
                f"{route.id:<3}{route.label[:33]:<34}{route.source:<14}{route.distance_miles:>8.1f}"
                f"{f'{hours} h {minutes:02d} m':>11}{len(route.geometry):>8}"
            )
        self.stdout.write("")
        self.stdout.write(f"fewer_than_three: {result.fewer_than_three}")
        if result.reason:
            self.stdout.write(f"reason: {result.reason}")
