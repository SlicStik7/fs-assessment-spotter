# CLAUDE.md: Weather-Aware Truck Routing (Spotter assessment)

Project memory. Read this before changing anything. The brief (`fs-assessment-spotter (1).pdf`, kept out of git) is reproduced in full under **The brief**. **Decisions** records how we resolved its ambiguities and is binding. If code and this file disagree, fix one of them in the same change.

## The brief

Build a **React + Django** web app that helps a truck driver choose the safest route based on **weather, load weight and travel time**.

### The user enters

- Origin and destination
- Departure date/time
- Load weight

### The app should

- Generate **3 route options** using a routing API.
- Sample weather every **10 / 25 / 50 miles**, using the truck's **estimated arrival time** at each checkpoint.
- Calculate weather risk using the provided risk/load rules.
- Recommend the best route, balancing **weather risk and travel time**.
- Show all routes, checkpoints, risk levels, ETAs and route summaries on a map.
- Show a **weather heatmap along the trip corridor** with a **0–48 hour forecast slider**.

Third-party APIs may be used for routing, geocoding and weather. We do not build a routing engine.

### Risk rules (as written in the brief)

Thresholds to classify weather at each checkpoint:

| Condition | Low         | Moderate  | High      | Severe    | No Travel |
| --------- | ----------- | --------- | --------- | --------- | --------- |
| Wind      | <25 mph     | 25–34     | 35–44     | 45–54     | ≥55 mph   |
| Rain      | <0.10 in/hr | 0.10–0.25 | 0.25–0.50 | 0.50–1.00 | >1.00     |
| Snow      | <0.5 in/hr  | 0.5–1.0   | 1.0–2.0   | 2.0–3.0   | >3.0      |

### Load rules (as written)

- ≥55 mph → **No Travel** for any load
- 45–54 mph + >30,000 lb → **No Travel**
- 35–44 mph + >40,000 lb → **Severe**

### Route recommendation (as written)

Prefer:

1. Fewest Severe miles
2. Fewest High miles
3. Lowest average risk
4. Shortest travel time

### Deliverables

- GitHub repository
- Hosted application
- 5–10 min Loom walkthrough

### Evaluation weights

| Weight | Area                                           |
| ------ | ---------------------------------------------- |
| 40%    | Routes, weather, risk and recommendation logic |
| 40%    | UI, map and heatmap smoothness and performance |
| 15%    | Code quality                                   |
| 5%     | Documentation and walkthrough                  |

> **Prioritize correctness and clarity over extra features.**

## Decisions

### Risk levels

`LOW=0, MODERATE=1, HIGH=2, SEVERE=3, NO_TRAVEL=4`

### Thresholds

The brief's bands share their edges (0.25 in/hr appears under both Moderate and High). Resolved: **lower bounds are inclusive**.

| Condition    | LOW   | MODERATE    | HIGH        | SEVERE      | NO_TRAVEL |
| ------------ | ----- | ----------- | ----------- | ----------- | --------- |
| Wind (mph)   | <25   | 25 – <35    | 35 – <45    | 45 – <55    | ≥55       |
| Rain (in/hr) | <0.10 | 0.10 – <0.25 | 0.25 – <0.50 | 0.50 – 1.00 | >1.00     |
| Snow (in/hr) | <0.5  | 0.5 – <1.0  | 1.0 – <2.0  | 2.0 – 3.0   | >3.0      |

Rain and snow SEVERE include their upper bound (1.00 in/hr rain and 3.0 in/hr snow are SEVERE), because the brief writes No Travel as strictly greater than.

### Wind source

Wind uses **hourly wind gusts**, because they are the conservative measure, and never less than the steady wind: under `"gusts"` the value is **max(gust, steady wind)**. Open-Meteo gives gusts as the preceding hour's maximum but steady wind at the hour itself, so live data does contain gusts below the steady wind (8 mph wind, 6 mph gusts). The reason label stays "Gusts". The choice lives in **one setting**, `RISK_WIND_METRIC = "gusts"` (or `"sustained"`) in `config/settings.py`, so it can be switched to sustained wind without touching the risk logic. `risk.py` does not import Django: callers read the setting and pass it in.

### Load rules

Load rules can only **raise** the level, never lower it:

- wind 45 – <55 mph and load >30,000 lb → NO_TRAVEL
- wind 35 – <45 mph and load >40,000 lb → SEVERE
- (≥55 mph is already NO_TRAVEL for any load, from the table.)
- Load thresholds are strict: exactly 30,000 / 40,000 lb does not trigger a rule.

### Checkpoint level

Checkpoint level = the **worst** of the wind, rain and snow levels.

- `wind_level` is reported **after** the load rules.
- `drivers` = the factor(s) whose level equals the checkpoint level; empty when the level is LOW.
- `reasons` = one string per factor above LOW, worst first (ties in wind, rain, snow order). The wind reason mentions the load only when a load rule raised the level. Labels: "Gusts" for the gusts metric, "Wind" for sustained.
- Negative or non-finite weather values and loads raise `ValueError`. Missing forecast data must be handled before classification, never silently treated as LOW.

### Route summary

- Each segment between two consecutive checkpoints gets the **worse** of its two endpoint levels (conservative). Callers include the origin and destination as checkpoints so the whole route is covered.
- **`severe_miles` counts Severe and No Travel miles** ("Severe or worse"), so No Travel miles never make a route look better on that key. `high_miles` is High only. `miles_by_level` keeps each level separate.
- `avg_risk` is the mileage-weighted average of the level numbers. A zero-length route uses its max level.

### Recommendation

Sort the routes by this key. Lower is better; the first route is recommended:

```
(route contains NO_TRAVEL, severe miles, high miles, mileage-weighted average risk, duration)
```

- Severe and high miles are rounded to whole miles, and `avg_risk` to 2 decimals, before comparing, so float noise never decides the winner.
- Routes tied on every key keep the routing API's order.
- The explanation comes from the first key where the winner and runner-up differ.
- If every route contains NO_TRAVEL, we still rank and recommend the best of them, but set `travel_advised = false` with the warning "All routes cross No Travel conditions — consider delaying departure."

### Checkpoints and ETAs

- `build_checkpoints(route, interval_miles, depart_at, apply_hos)`, with `interval_miles` 10, 25 or 50. Checkpoints sit at mile 0, every `interval_miles`, and at the destination (no duplicate when the route length is an exact multiple).
- Distances and drive times come from the Mapbox per-segment annotations, not from re-measuring the geometry, so the last checkpoint's drive time equals Mapbox's duration. Position and drive time are interpolated linearly within a segment.
- `eta` = `depart_at` + `elapsed_seconds`, in UTC. `elapsed_seconds` includes the HOS breaks when `apply_hos` is on, otherwise it equals `drive_seconds`.

### Hours of service (HOS)

A 15 h drive can't happen in one go, so ETAs include the driver's breaks (`services/hos.py`, `drive_to_elapsed`). A simplified US property-carrying model:

- a 30-minute break after 8 h of cumulative driving;
- a 10 h off-duty reset after 11 h of driving, which restarts both counters. An 11 h shift therefore has exactly one break, at 8 h.
- A break or reset is taken only when driving continues past the limit: arriving after exactly 8 h (or 11 h) of driving adds nothing first.
- Default on: `APPLY_HOS_BREAKS = True` in `config/settings.py`. Plan requests can override it.

Simplifications: no 14 h on-duty window (11 h driving + 0.5 h break fits in it anyway); no 60/70 h weekly limit or 34 h restart; no sleeper-berth split; no time for fuel, loading or inspections; the driver starts fully rested; breaks are taken exactly at the limit, wherever the truck is.

### Departure window

`validate_departure` (`services/departure.py`) accepts a timezone-aware departure from now − 1 h to now + 5 days (both inclusive) and returns it in UTC. Otherwise it raises `InvalidDeparture` (a `ValueError`) with a message naming the allowed window. Five days keeps the trip plus the 48 h heatmap inside Open-Meteo's 16-day forecast.

### Plan

- `services/plan.py` runs: resolve places (a `query` is geocoded, first result) → reject if under 1 mile apart → `get_route_options` → `build_checkpoints` per route → **one** `get_samples` call for every checkpoint of every route → `classify_checkpoint` → `summarize_route` → `rank_routes`.
- **Ranking uses door-to-door time** (`elapsed_seconds`, HOS breaks included when applied) as "travel time", because that is when the truck arrives.
- **Map geometry** is simplified with Ramer–Douglas–Peucker (`geo.simplify_indices`, tolerance 0.0005°, about 50 m, planar, iterative). All calculations use the full geometry. Measured: about 10,000 points become 450–750.
- **`risk_segments`**: one piece per consecutive pair of checkpoints, from the first checkpoint's exact position, through the kept route points between them, to the second. A piece's level is the worse of its two checkpoints (the `summarize_route` rule), so per-level piece miles add up to `miles_by_level`. Route points within 1e-6 mi of a checkpoint are left out, since the checkpoint marks that spot.
- **`corridor`**: each route resampled every 15 km (`geo.resample`), rounded to 3 decimals, in rank order. The frontend sends it back to `/api/heatmap/`.
- Numbers are rounded for the wire: coordinates 5 decimals, miles 2, wind 1, rain/snow 3, seconds whole, times ISO 8601 UTC with `Z`.

### Heatmap

- Stateless: the request carries the corridor, so any worker can answer.
- **Grid:** lattice points (multiples of the spacing in lat and lon) within 60 km of any corridor point. Spacing starts at 0.25° and widens through 0.3, 0.4, 0.5, 0.6, 0.75, 1.0, 1.25, 1.5, 2.0° until there are at most **250 points** (Open-Meteo counts every location toward its free daily limit). Past 2.0° the request fails with `corridor_too_large`. Fixed lattices mean repeated requests reuse the same weather cells and the cache. Points are sorted by latitude, then longitude.
- **Hours:** 49 entries, from `depart_at` rounded **down** to the hour, then +1 h each to +48 h. The value at hour H is Open-Meteo's value stamped H (covering H−1 h to H).
- **Score** (`risk.risk_score`): per factor, its level plus the fraction of the way through the band its value falls in (wind 25 → 1.0, 30 → 1.5, 34.99 → 1.99). A load rule raises the level but keeps the fraction (40 mph with > 40,000 lb → 3.5). No Travel is 4.0. The worst factor wins. The fraction is capped at 0.99, so `floor(score)` is always the level: 1.00 in/hr rain (inclusive Severe top) scores 3.99, not 4.0.

### Errors

Every API error is `{"error": {"code", "message"}}`. Validation errors add `"fields"`: `{"path": ["message", ...]}`, with nested paths joined by dots (`origin.lat`). Messages are user-facing. A field message is prefixed with a readable field name ("Load weight", "Departure time", "Origin query") unless it already starts with it.

| HTTP | code | When |
| --- | --- | --- |
| 400 | `invalid_request` | Field validation, including a departure outside the window (`fields.depart_at`) |
| 400 | `malformed_request` | Body is not valid JSON |
| 400 | `same_location` | Origin and destination less than 1 mile apart |
| 400 | `corridor_too_large` | Heatmap grid over 250 points even at 2.0° |
| 404 | `location_not_found` | Geocoding found nothing ("Origin not found: no place matches '…'.") |
| 404 | `no_route` | Mapbox found no drivable route |
| 404 / 405 / 415 | `not_found` / `method_not_allowed` / `unsupported_media_type` | DRF's own errors |
| 503 | `routing_busy` | Mapbox HTTP 429: "Routing service is busy, try again in a minute." |
| 503 | `routing_unavailable` | Mapbox timeouts, connection errors, 5xx |
| 503 | `service_not_configured` | No or rejected Mapbox token (details only in the log) |
| 503 | `weather_busy` | Open-Meteo HTTP 429: "Weather service is busy, try again in a minute." |
| 503 | `weather_unavailable` | Open-Meteo failures, missing values, ETA outside the forecast |
| 500 | `server_error` | Anything unexpected: logged with its traceback, generic message to the client |

`handler404`/`handler500` give the same shape for URLs outside the API views (when `DEBUG` is off). No traceback and no token ever reach the client.

### Performance

- `GZipMiddleware` (right after CORS). Measured, Chicago → Denver every 25 mi: plan 145 KB → 26 KB gzipped, heatmap 57 KB → 11 KB.
- Cache: `LocMemCache` when `DEBUG`, otherwise `FileBasedCache` in `<tempdir>/truck-routing-cache`, so gunicorn workers share it. `MAX_ENTRIES` 20,000 (Django's default of 300 would evict weather cells mid-plan). Tests force `LocMemCache`.
- Measured live plan time (two text queries geocoded, warm): 4–6 s, mostly Mapbox. Autocomplete sends coordinates, which skips geocoding.

### Frontend

- **Basemap:** OpenFreeMap Positron (`https://tiles.openfreemap.org/styles/positron`), free and keyless.
- **maplibre-gl 6 worker:** maplibre looks for `maplibre-gl-worker.mjs` next to its own module, which neither Vite's dev pre-bundle nor the production build provides. `RouteMap.tsx` imports the worker with `?url`, loads maplibre lazily (its own 1 MB chunk), calls `setWorkerUrl` on it and passes it to `<Map mapLib>`. `vite.config.ts` pre-bundles `maplibre-gl` and `react-map-gl/maplibre` together (`optimizeDeps.include`) so both use one maplibre instance.
- **Colours and labels** for risk levels live only in `src/lib/risk.ts`: Low `#16a34a`, Moderate `#eab308`, High `#f97316`, Severe `#dc2626`, No Travel `#7e22ce`.
- **Map layers** are GeoJSON layers built with `useMemo`: unselected routes are thin and grey, with a wide invisible hit layer for clicking. The selected route is drawn from `risk_segments` as **one** line layer with a data-driven colour; checkpoints are one circle layer. Only the origin and destination are DOM markers.
- **Camera:** fit all routes after a plan; fit the selected route when the user picks another; fly to a checkpoint clicked in the list.
- **Times** are shown in the browser's time zone with its short name. The departure input is a `datetime-local` value sent with the browser's offset.
- **Place inputs:** a picked suggestion sends `{lat, lon, name}`, typed text sends `{query}`. Suggestions are fetched only when the user types (300 ms debounce), never when an example fills the form.

## Stack

- **Backend:** Django 5 (pinned to the 5.2 LTS line) + Django REST Framework, in `/backend`. Python virtual env at `backend/.venv` (we develop on Windows).
- **Frontend:** React + TypeScript (Vite), Tailwind CSS (v4, via `@tailwindcss/vite`), in `/frontend`.
- **Map:** MapLibre GL through `react-map-gl` (import from `react-map-gl/maplibre`). No map key needed.

## External APIs

- **Mapbox Directions + Geocoding.** The token is in the backend env var `MAPBOX_TOKEN`. **The token must never be sent to the browser.** The frontend talks only to our backend, and the backend calls Mapbox.
- **Open-Meteo forecast.** No key. Many coordinates per request (chunks of up to 100). Units: `wind_speed_unit=mph`, `precipitation_unit=inch`.

### Mapbox decisions (checked against the docs, Dec 2026)

- **Client** (`services/mapbox.py`) is the only code that reads `MAPBOX_TOKEN`. It uses a 10 s timeout and maps failures to `ConfigError` (no token, or HTTP 401/403), `LocationNotFound`, `NoRouteFound` (`NoRoute`/`NoSegment` codes, which Directions returns with HTTP 200) and `UpstreamError` (timeouts, connection errors, 5xx, other 4xx), with its subclass `RateLimited` for 429. requests' exceptions embed the URL and therefore the token, so they are replaced (`from None`), never chained or logged. One shared `requests.Session` reuses TLS connections (measured: about 1 s saved per request). `routing/api_errors.py` turns the exceptions into the error shape under **Errors**.
- **Geocoding v6 forward** (`/search/geocode/v6/forward`), with `country=GEOCODE_COUNTRIES` (setting, `"us,ca"`), `limit` up to 10 and `autocomplete=true`. Queries are normalized (lower-case, whitespace collapsed, `;` removed, since Mapbox rejects it). At least 3 characters after normalizing, at most 256 (Mapbox's limit). Cached 24 h by normalized query, countries and limit. `GET /api/geocode/?q=` returns `[{name, full_address, lat, lon}]`.
- **Directions profile `mapbox/driving`** with `geometries=geojson`, `overview=full`, `annotations=distance,duration`, `steps=false`. Segment arrays are per pair of geometry points (meters, seconds), concatenated across legs.
- **Truck weight:** the driving profile supports `max_weight` in metric tons (0–100; Mapbox defaults to 2.5 t). We send gross weight = load + `TRUCK_TARE_LB` (setting, 35,000 lb), capped at 100 t. **Limitation:** this only avoids roads with posted weight limits, and Mapbox notes its coverage varies by region. `mapbox/driving` is still a car profile: it doesn't know truck routes, hazmat rules or truck speed limits. `max_height`/`max_width` exist but we don't send them (the brief has no height input).
- **Departure:** `depart_at` (UTC, `YYYY-MM-DDThh:mm:ssZ`) is sent only when it is in the future, so Mapbox's time-dependent durations match the trip. A past or current time is left out.
- **Cache key** for routes: origin and destination rounded to 4 decimals, load, **and the departure hour (UTC)**. The departure hour is in the key because `depart_at` changes the durations. TTL 1 h.
- **Three routes:** the primary request uses `alternatives=true` (at most 2 alternatives, sometimes none). If fewer than 3 come back, we request via-waypoint routes:
  - Via points sit at the fastest route's midpoint (by distance), offset perpendicular to the straight origin→destination line by 12% of the straight-line distance, then 25%. Order: 12% left, 12% right, 25% left, 25% right (left = left of the direction of travel).
  - The via point goes in the middle of the coordinates with `waypoints=0;2`, so it is not a stop and the route stays one leg. Via requests use `alternatives=false`.
  - At most 4 extra requests, sent in **two parallel waves**: both 12% points, then (only if still short) both 25% points. Candidates are judged in the fixed order above whatever answers first, so the result doesn't depend on timing. A wave can fetch one candidate that isn't needed. `NoRoute`/`NoSegment` and upstream errors on an offset skip it.
  - A candidate is dropped if over 85% of its length lies within 2 km of **any existing route** (union, so a route stitched from two existing ones is not "distinct"). Measured on up to 200 evenly spaced samples against the other routes densified to 0.5 km, using a grid index.
  - Routes get ids A/B/C by duration, `source` `mapbox` or `via_waypoint`, and a label from the leg summaries. Mapbox writes them as "I 20 East, I 20", so each road is tidied ("I 20 East" → "I-20": interstates hyphenated, a trailing North/South/East/West(bound) dropped) and then de-duplicated. An empty summary falls back to "Route A". With fewer than 3 we return what we have, plus `fewer_than_three=true` and a `reason`.
  - Via routes are not limited in extra time or distance; ranking (risk first, then duration) decides whether a detour is worth it.

### Open-Meteo decisions (checked against the docs, Dec 2026)

- **Request:** `/v1/forecast` with comma-separated `latitude`/`longitude`, `hourly=wind_speed_10m,wind_gusts_10m,rain,showers,snowfall`, `wind_speed_unit=mph`, `precipitation_unit=inch`, `timezone=GMT`, `timeformat=unixtime`, `past_hours=2`, `forecast_hours=384` (the maximum, 16 days). Several locations come back as a JSON list in request order; one location comes back as an object. Errors are HTTP 400 with `{"error": true, "reason": ...}`.
- **Rates:** rain rate = `rain` + `showers` (Open-Meteo's `rain` excludes convective showers). Snow rate = `snowfall` (inches of snow, not water equivalent, as the brief's thresholds assume). Both are sums over the **preceding hour**, so they are used directly as in/hr. `wind_gusts_10m` is the preceding hour's maximum; `wind_speed_10m` is instantaneous.
- **ETA → forecast hour: round UP** to the next whole hour (14:20 → 15:00; exactly 14:00 stays 14:00), because the value stamped 15:00 covers 14:00–15:00, the time just before it.
- **Cells:** points are rounded to 0.1° (about 11 km, half-up) and each unique cell is fetched once, across all routes and the heatmap.
- **Cache:** each cell's hourly series for 30 min, keyed by cell and the current UTC hour. Only missing cells are fetched.
- **Fetching:** chunks of up to 100 locations, at most 4 requests in parallel, 15 s timeout, over one shared `requests.Session` (pool sized for the 4 parallel requests). Measured: about 1.1–1.4 s and 106 KB (compressed) for 100 locations × 386 h when warm; cold starts take 4–6 s. HTTP 429 raises `WeatherBusy`, a `WeatherUnavailable` subclass.
- **Missing data:** the last few hours of the 16-day range are null in practice. A null value at a needed hour, an ETA outside the series, timeouts, HTTP errors and malformed responses all raise `WeatherUnavailable` with a clear message. Missing data is never treated as Low.
- `get_samples([(lat, lon, eta), ...])` returns `WeatherSample`s in input order. `get_hourly_series(cells, start, hours)` returns `hours` consecutive samples per cell from the forecast hour covering `start`, for the heatmap.

## API contract

The frontend builds directly against this. Change the code and this section together.

### `POST /api/plan/`

Request (JSON):

```jsonc
{
  "origin":      {"lat": 41.882, "lon": -87.632, "name": "Chicago, Illinois, United States"}, // from autocomplete; name optional
  "destination": {"query": "Denver, CO"},           // or free text: geocoded, first result (3–256 chars)
  "depart_at": "2026-12-19T06:00:00Z",              // ISO 8601 with offset; now − 1 h … now + 5 days
  "load_lb": 35000,                                  // integer 1–80,000
  "interval_miles": 25,                              // 10 | 25 | 50, default 25
  "apply_hos": true                                  // default true
}
```

A place is either `{lat, lon, name?}` or `{query}`, not both.

Response 200:

```jsonc
{
  "request": {
    "origin":      {"name": "Chicago, Illinois, United States", "lat": 41.88195, "lon": -87.63236},
    "destination": {"name": "Denver, Colorado, United States", "lat": 39.74173, "lon": -104.98606},
    "depart_at": "2026-12-19T06:00:00Z", "load_lb": 35000, "interval_miles": 25, "apply_hos": true
  },
  "recommended_route_id": "A",
  "recommendation_reason": "Same severe and high miles; lower average risk (0.12 vs 0.29)",
  "travel_advised": true,
  "warning": null,                      // "All routes cross No Travel conditions — consider delaying departure."
  "fewer_than_three": false,
  "fewer_than_three_reason": null,
  "routes": [                           // rank order: routes[0] is the recommendation
    {
      "id": "A",                        // A/B/C by Mapbox duration (not by rank)
      "label": "I-80, I-76",
      "source": "mapbox",               // or "via_waypoint"
      "rank": 1,
      "is_recommended": true,
      "distance_miles": 1003.1,
      "drive_seconds": 51060,           // driving only
      "elapsed_seconds": 88888,         // door to door, HOS breaks included when applied
      "arrive_at": "2026-12-20T06:41:28Z",
      "summary": {
        "miles_by_level": [928.11, 25.0, 50.0, 0.0, 0.0],   // index = level: Low, Moderate, High, Severe, No Travel
        "severe_miles": 0.0,            // Severe + No Travel
        "high_miles": 50.0,
        "avg_risk": 0.12,               // mileage-weighted, 0–4
        "max_level": 2,
        "has_no_travel": false
      },
      "geometry": [[-87.63236, 41.88195], ...],             // [lon, lat], simplified (RDP 0.0005°)
      "risk_segments": [                // one per consecutive checkpoint pair
        {"start_mi": 0.0, "end_mi": 25.0, "level": 0, "coordinates": [[lon, lat], ...]}
      ],
      "checkpoints": [
        {
          "index": 0, "miles": 0.0, "lat": 41.88195, "lon": -87.63236,
          "eta": "2026-12-19T06:00:00Z", "drive_seconds": 0, "elapsed_seconds": 0,
          "weather": {"wind_mph": 5.1, "gust_mph": 8.3, "rain_in_hr": 0.0, "snow_in_hr": 0.0},
          "risk": {
            "level": 0, "label": "Low",
            "wind_level": 0, "rain_level": 0, "snow_level": 0,   // wind_level after load rules
            "drivers": [],              // factors at the checkpoint level: "wind" | "rain" | "snow"
            "reasons": []               // e.g. "Gusts 45.4 mph + 35,000 lb load → No Travel", worst first
          }
        }
      ]
    }
  ],
  "corridor": [[[-87.632, 41.882], ...], ...],   // per route (rank order), about every 15 km: send to /api/heatmap/
  "meta": {
    "generated_at": "2026-12-18T09:00:00Z",
    "wind_metric": "gusts",
    "hos_applied": true,
    "level_labels": ["Low", "Moderate", "High", "Severe", "No Travel"],
    "timing_ms": {"routing": 3161, "weather": 1465, "total": 4819}
  }
}
```

Levels are integers 0–4 everywhere (`LOW=0 … NO_TRAVEL=4`); `meta.level_labels[level]` names them.

### `POST /api/heatmap/`

Request (JSON), sent after the plan has rendered:

```jsonc
{
  "corridor": [[[-87.632, 41.882], ...], ...],   // from the plan response: ≤ 5 lines, ≤ 3,000 points, [lon, lat]
  "depart_at": "2026-12-19T06:00:00Z",           // same rules as the plan
  "load_lb": 35000
}
```

Response 200:

```jsonc
{
  "hours": [1797660000, ...],           // 49 unix timestamps (s): depart_at rounded down to the hour, +0 … +48 h
  "points": [[-105.0, 39.5], ...],      // [lon, lat] lattice points, ≤ 250, sorted by lat then lon
  "scores": [[0.42, 0.45, ...], ...],   // per point: 49 continuous scores 0.0–4.0, 2 decimals
  "levels": [[0, 0, ...], ...],         // per point: 49 integer levels; floor(score) == level
  "spacing_deg": 0.25                   // lattice spacing used
}
```

### Errors

Any status other than 200: `{"error": {"code": "...", "message": "...", "fields"?: {"path": ["..."]}}}`. Codes and statuses are listed under **Decisions → Errors**.

### Other endpoints

- `GET /api/health/` → `{"status": "ok"}`
- `GET /api/geocode/?q=…` (3–256 characters) → `[{"name", "full_address", "lat", "lon"}]`, US and Canada, up to 5

## Conventions

- All routing, weather and risk logic lives in the **backend** as **pure, type-hinted, tested Python functions** in the services package `backend/routing/services/`. Keep HTTP calls to external APIs separate from the logic, so the logic can be tested without the network.
- **Views stay thin:** validate input, call services, return the result.
- **No database models.** SQLite is configured only because Django needs a database.
- **Cache external API calls** with Django's cache framework (`django.core.cache`).
- Configuration comes from environment variables (`backend/.env`, `frontend/.env`), loaded with python-dotenv on the backend. Every variable is listed in the matching `.env.example`. Never commit a `.env`.
- Commit messages use conventional prefixes (`feat:`, `fix:`, `chore:`, `docs:`, `test:`).

## Rules

- Correctness and clarity come before extra features.
- No auth, and no features beyond the brief.

## Layout

```
backend/
  config/            Django project (settings read from .env)
  routing/           the app: urls.py, views.py (thin), serializers.py (validation), api_errors.py (error shape)
    services/        routing, weather and risk logic
      risk.py        risk levels, checkpoint classification, route summary, ranking
      geo.py         distances, resampling, offsets, route overlap (pure)
      mapbox.py      Mapbox HTTP client and exceptions (only place the token is used)
      geocoding.py   place search for autocomplete
      directions.py  three route options, via-waypoint fill
      hos.py         hours-of-service breaks: drive time -> elapsed time
      checkpoints.py checkpoints every 10/25/50 mi with drive time and ETA
      weather.py     Open-Meteo client: 0.1° cells, cache, chunked parallel fetch
      departure.py   departure-time window validation
      plan.py        the plan: routes, checkpoints, weather, risk, ranking, response JSON
      heatmap.py     corridor lattice and hourly 0-4 risk scores
    management/commands/try_routes.py       manual live check: routes
    management/commands/try_checkpoints.py  manual live check: checkpoints, weather, risk
    management/commands/try_plan.py         manual live check: plan, recommendation, heatmap, payload sizes
    tests/           pytest tests (HTTP mocked with `responses`; conftest gives a fake token)
  pytest.ini
  requirements.txt
frontend/
  vite.config.ts     maplibre pre-bundling, vitest (TZ fixed to America/Denver)
  src/
    main.tsx         entry
    App.tsx          layout, plan request state, selected route and checkpoint, server wake-up banner
    api/types.ts     types mirroring the API contract
    api/client.ts    fetch wrapper (VITE_API_BASE_URL), ApiError from our error shape
    lib/risk.ts      risk colours and labels (shared with the heatmap)
    lib/format.ts    miles, durations, local times, datetime-local -> ISO
    lib/place.ts     place input value -> {lat, lon, name} or {query}
    lib/styles.ts    shared input classes
    components/      PlanForm, PlaceField (autocomplete), RecommendationBanner, RouteCard,
                     CheckpointList, LevelChip, RiskLegend, RouteMap
    **/*.test.ts     vitest tests for the pure helpers
```

## Environment variables

| Variable               | Where    | Purpose                                         |
| ---------------------- | -------- | ----------------------------------------------- |
| `SECRET_KEY`           | backend  | Django secret key (required)                    |
| `DEBUG`                | backend  | `True` locally, `False` when hosted             |
| `ALLOWED_HOSTS`        | backend  | Comma-separated host names                      |
| `CORS_ALLOWED_ORIGINS` | backend  | Comma-separated origins allowed to call the API |
| `MAPBOX_TOKEN`         | backend  | Mapbox Directions + Geocoding (server-side only) |
| `VITE_API_BASE_URL`    | frontend | Backend base URL, default `http://localhost:8000` |

## Commands

Backend (from `backend/`, PowerShell):

```powershell
.\.venv\Scripts\python.exe -m pytest           # tests
.\.venv\Scripts\python.exe manage.py runserver  # API on http://localhost:8000
.\.venv\Scripts\python.exe manage.py try_routes "Chicago, IL" "Denver, CO" --load 35000  # live Mapbox check
.\.venv\Scripts\python.exe manage.py try_checkpoints "Chicago, IL" "Denver, CO" --load 35000 --interval 25 --depart 2026-12-19T06:00:00Z  # live weather + risk check
.\.venv\Scripts\python.exe manage.py try_plan "Salt Lake City, UT" "Cheyenne, WY" --load 35000 --interval 25 --depart 2026-12-19T06:00:00Z  # plan + heatmap
```

Frontend (from `frontend/`):

```powershell
npm run dev     # http://localhost:5173
npm run lint    # oxlint
npm run build   # type-check + production build
npm test        # vitest
```

Run `npm test` from PowerShell. From Git Bash (`/f/...`, a lower-case drive letter) every suite fails with "Cannot read properties of undefined (reading 'config')": a known vitest problem on Windows when the drive letter's case differs.
