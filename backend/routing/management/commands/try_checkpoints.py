"""Manual check against live Mapbox and Open-Meteo:

python manage.py try_checkpoints "Chicago, IL" "Denver, CO" --load 35000 --interval 25 --depart 2026-12-19T06:00:00Z
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser

from routing.services.checkpoints import VALID_INTERVALS_MILES, Checkpoint, build_checkpoints
from routing.services.departure import InvalidDeparture, validate_departure
from routing.services.directions import get_route_options
from routing.services.geo import LatLon
from routing.services.geocoding import find_place
from routing.services.mapbox import MapboxError
from routing.services.risk import CheckpointRisk, WeatherSample, classify_checkpoint
from routing.services.weather import WeatherUnavailable, cell_of, get_samples

FIRST, LAST = 4, 2


def _hm(seconds: float) -> str:
    hours, minutes = divmod(round(seconds / 60), 60)
    return f"{hours} h {minutes:02d} m"


class Command(BaseCommand):
    help = "Print each route's checkpoints with ETA, forecast weather and risk."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("origin")
        parser.add_argument("destination")
        parser.add_argument("--load", type=float, default=35_000, help="Load weight in lb")
        parser.add_argument("--interval", type=int, choices=VALID_INTERVALS_MILES, default=25)
        parser.add_argument(
            "--depart", type=datetime.fromisoformat, help="ISO 8601 departure (default: now; no zone = UTC)"
        )
        parser.add_argument("--no-hos", action="store_true", help="Leave out hours-of-service breaks")

    def handle(self, *args: Any, **options: Any) -> None:
        depart_at: datetime = options["depart"] or datetime.now(UTC)
        if depart_at.tzinfo is None:
            depart_at = depart_at.replace(tzinfo=UTC)
        load_lb: float = options["load"]
        interval: int = options["interval"]
        apply_hos = settings.APPLY_HOS_BREAKS and not options["no_hos"]
        wind_metric = settings.RISK_WIND_METRIC

        try:
            depart_at = validate_departure(depart_at)
            origin = find_place(options["origin"])
            destination = find_place(options["destination"])
            result = get_route_options(
                LatLon(origin.lat, origin.lon), LatLon(destination.lat, destination.lon), depart_at, load_lb
            )
            per_route = [build_checkpoints(r, interval, depart_at, apply_hos) for r in result.routes]
            everything = [cp for checkpoints in per_route for cp in checkpoints]
            started = time.perf_counter()
            samples = get_samples([(cp.lat, cp.lon, cp.eta) for cp in everything])
            fetch_seconds = time.perf_counter() - started
        except (InvalidDeparture, MapboxError, WeatherUnavailable) as exc:
            raise CommandError(f"{type(exc).__name__}: {exc}") from None

        cells = {cell_of(cp.lat, cp.lon) for cp in everything}
        self.stdout.write(f"{origin.full_address} -> {destination.full_address}")
        self.stdout.write(
            f"Load {load_lb:,.0f} lb, depart {depart_at:%a %Y-%m-%d %H:%M} UTC, every {interval} mi, "
            f"HOS breaks {'on' if apply_hos else 'off'}, wind metric {wind_metric}"
        )
        self.stdout.write(
            f"Weather: {len(everything)} checkpoints in {len(cells)} unique 0.1-degree cells, "
            f"fetched in {fetch_seconds:.2f} s"
        )

        sample_iter = iter(samples)
        for route, checkpoints in zip(result.routes, per_route):
            rows = [(cp, s, classify_checkpoint(s, load_lb, wind_metric)) for cp, s in zip(checkpoints, sample_iter)]
            end = checkpoints[-1]
            self.stdout.write("")
            self.stdout.write(
                f"Route {route.id}  {route.label} ({route.source}): {route.distance_miles:.1f} mi, "
                f"drive {_hm(end.drive_seconds)}, elapsed {_hm(end.elapsed_seconds)}, "
                f"arrive {end.eta:%a %H:%M} UTC, {len(checkpoints)} checkpoints"
            )
            self.stdout.write(
                f"  {'#':>3} {'miles':>7}  {'ETA (UTC)':<15}{'wind/gust':>10}{'rain':>6}{'snow':>6}  "
                f"{'risk':<10}reasons"
            )
            shown = rows if len(rows) <= FIRST + LAST else [*rows[:FIRST], None, *rows[-LAST:]]
            for row in shown:
                self.stdout.write("  ..." if row is None else self._row(*row))

        self.stdout.write("")
        self.stdout.write(f"fewer_than_three: {result.fewer_than_three}")

    @staticmethod
    def _row(cp: Checkpoint, sample: WeatherSample, risk: CheckpointRisk) -> str:
        wind = f"{sample.wind_speed_mph:.0f}/{sample.wind_gust_mph:.0f}"
        reasons = "; ".join(risk.reasons) or "-"
        return (
            f"  {cp.index:>3} {cp.distance_from_start_miles:>7.1f}  {cp.eta:%a %d %H:%M}  "
            f"{wind:>10}{sample.rain_in_hr:>6.2f}{sample.snow_in_hr:>6.2f}  {risk.level.label:<10}{reasons}"
        )
