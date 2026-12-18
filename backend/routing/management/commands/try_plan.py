"""Manual check of the plan and heatmap services against live Mapbox and Open-Meteo:

python manage.py try_plan "Chicago, IL" "Denver, CO" --load 35000 --interval 25 --depart 2026-12-19T06:00:00Z
"""

from __future__ import annotations

import gzip
import time
from datetime import UTC, datetime
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from rest_framework.renderers import JSONRenderer

from routing.services.checkpoints import VALID_INTERVALS_MILES
from routing.services.departure import InvalidDeparture, validate_departure
from routing.services.heatmap import build_heatmap
from routing.services.mapbox import MapboxError
from routing.services.plan import PlaceInput, PlanInputError, PlanRequest, build_plan
from routing.services.weather import WeatherUnavailable


def _hm(seconds: float) -> str:
    hours, minutes = divmod(round(seconds / 60), 60)
    return f"{hours} h {minutes:02d} m"


def _sizes(data: Any) -> str:
    raw = JSONRenderer().render(data)  # what the API sends, before GZipMiddleware
    return f"{len(raw) / 1024:.1f} KB raw, {len(gzip.compress(raw)) / 1024:.1f} KB gzipped"


class Command(BaseCommand):
    help = "Plan a trip and build its heatmap, printing summaries, the recommendation and payload sizes."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("origin")
        parser.add_argument("destination")
        parser.add_argument("--load", type=int, default=35_000, help="Load weight in lb")
        parser.add_argument("--interval", type=int, choices=VALID_INTERVALS_MILES, default=25)
        parser.add_argument(
            "--depart", type=datetime.fromisoformat, help="ISO 8601 departure (default: now; no zone = UTC)"
        )
        parser.add_argument("--no-hos", action="store_true", help="Leave out hours-of-service breaks")

    def handle(self, *args: Any, **options: Any) -> None:
        depart_at: datetime = options["depart"] or datetime.now(UTC)
        if depart_at.tzinfo is None:
            depart_at = depart_at.replace(tzinfo=UTC)
        try:
            request = PlanRequest(
                origin=PlaceInput(query=options["origin"]),
                destination=PlaceInput(query=options["destination"]),
                depart_at=validate_departure(depart_at),
                load_lb=options["load"],
                interval_miles=options["interval"],
                apply_hos=not options["no_hos"],
            )
            plan = build_plan(request)
            started = time.perf_counter()
            heatmap = build_heatmap(plan["corridor"], request.depart_at, request.load_lb)
            heatmap_ms = (time.perf_counter() - started) * 1000
        except (InvalidDeparture, PlanInputError, MapboxError, WeatherUnavailable) as exc:
            raise CommandError(f"{type(exc).__name__}: {exc}") from None

        echo, meta = plan["request"], plan["meta"]
        self.stdout.write(f"{echo['origin']['name']} -> {echo['destination']['name']}")
        self.stdout.write(
            f"Load {echo['load_lb']:,} lb, depart {echo['depart_at']}, every {echo['interval_miles']} mi, "
            f"HOS {'on' if meta['hos_applied'] else 'off'}, wind metric {meta['wind_metric']}"
        )
        labels = meta["level_labels"]
        for route in plan["routes"]:
            s = route["summary"]
            mark = "  <- recommended" if route["is_recommended"] else ""
            self.stdout.write("")
            self.stdout.write(
                f"#{route['rank']} Route {route['id']}  {route['label']} ({route['source']}){mark}"
            )
            self.stdout.write(
                f"   {route['distance_miles']:.1f} mi, drive {_hm(route['drive_seconds'])}, "
                f"elapsed {_hm(route['elapsed_seconds'])}, arrive {route['arrive_at']}"
            )
            by_level = ", ".join(
                f"{label} {miles:.0f}" for label, miles in zip(labels, s["miles_by_level"]) if miles >= 0.5
            )
            self.stdout.write(
                f"   severe {s['severe_miles']:.0f} mi, high {s['high_miles']:.0f} mi, avg risk {s['avg_risk']:.2f}, "
                f"max {labels[s['max_level']]} | miles by level: {by_level}"
            )
            worst = max(route["checkpoints"], key=lambda cp: (cp["risk"]["level"], -cp["index"]))
            if worst["risk"]["level"] > 0:
                self.stdout.write(
                    f"   worst checkpoint: mile {worst['miles']:.0f} at {worst['eta']}, "
                    f"{worst['risk']['label']}: {'; '.join(worst['risk']['reasons'])}"
                )
            self.stdout.write(
                f"   {len(route['checkpoints'])} checkpoints, {len(route['geometry'])} map points, "
                f"{len(route['risk_segments'])} risk segments"
            )

        self.stdout.write("")
        self.stdout.write(f"Recommended: Route {plan['recommended_route_id']}. {plan['recommendation_reason']}")
        self.stdout.write(f"travel_advised: {plan['travel_advised']}" + (f", warning: {plan['warning']}" if plan["warning"] else ""))
        self.stdout.write(f"fewer_than_three: {plan['fewer_than_three']}")
        t = meta["timing_ms"]
        self.stdout.write(f"Plan: {_sizes(plan)}; routing {t['routing']} ms, weather {t['weather']} ms, total {t['total']} ms")
        self.stdout.write(
            f"Heatmap: {len(heatmap['points'])} points at {heatmap['spacing_deg']} deg x {len(heatmap['hours'])} hours, "
            f"{_sizes(heatmap)}, built in {heatmap_ms:.0f} ms"
        )
