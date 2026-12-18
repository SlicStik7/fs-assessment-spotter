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

Wind uses **hourly wind gusts**, because they are the conservative measure. The choice lives in **one setting**, `RISK_WIND_METRIC = "gusts"` (or `"sustained"`) in `config/settings.py`, so it can be switched to sustained wind without touching the risk logic. `risk.py` does not import Django: callers read the setting and pass it in.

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

## Stack

- **Backend:** Django 5 (pinned to the 5.2 LTS line) + Django REST Framework, in `/backend`. Python virtual env at `backend/.venv` (we develop on Windows).
- **Frontend:** React + TypeScript (Vite), Tailwind CSS (v4, via `@tailwindcss/vite`), in `/frontend`.
- **Map:** MapLibre GL through `react-map-gl` (import from `react-map-gl/maplibre`). No map key needed.

## External APIs

- **Mapbox Directions + Geocoding.** The token is in the backend env var `MAPBOX_TOKEN`. **The token must never be sent to the browser.** The frontend talks only to our backend, and the backend calls Mapbox.
- **Open-Meteo forecast.** No key. Many coordinates per request (chunks of up to 100). Units: `wind_speed_unit=mph`, `precipitation_unit=inch`.

### Mapbox decisions (checked against the docs, Dec 2026)

- **Client** (`services/mapbox.py`) is the only code that reads `MAPBOX_TOKEN`. It uses a 10 s timeout and maps failures to `ConfigError` (no token, or HTTP 401/403), `LocationNotFound`, `NoRouteFound` (`NoRoute`/`NoSegment` codes, which Directions returns with HTTP 200) and `UpstreamError` (timeouts, connection errors, 429, 5xx, other 4xx). requests' exceptions embed the URL and therefore the token, so they are replaced (`from None`), never chained or logged. `routing/api_errors.py` turns these into JSON: 503 (config, with no details), 404, 422 and 502.
- **Geocoding v6 forward** (`/search/geocode/v6/forward`), with `country=GEOCODE_COUNTRIES` (setting, `"us,ca"`), `limit` up to 10 and `autocomplete=true`. Queries are normalized (lower-case, whitespace collapsed, `;` removed, since Mapbox rejects it). At least 3 characters after normalizing, at most 256 (Mapbox's limit). Cached 24 h by normalized query, countries and limit. `GET /api/geocode/?q=` returns `[{name, full_address, lat, lon}]`.
- **Directions profile `mapbox/driving`** with `geometries=geojson`, `overview=full`, `annotations=distance,duration`, `steps=false`. Segment arrays are per pair of geometry points (meters, seconds), concatenated across legs.
- **Truck weight:** the driving profile supports `max_weight` in metric tons (0–100; Mapbox defaults to 2.5 t). We send gross weight = load + `TRUCK_TARE_LB` (setting, 35,000 lb), capped at 100 t. **Limitation:** this only avoids roads with posted weight limits, and Mapbox notes its coverage varies by region. `mapbox/driving` is still a car profile: it doesn't know truck routes, hazmat rules or truck speed limits. `max_height`/`max_width` exist but we don't send them (the brief has no height input).
- **Departure:** `depart_at` (UTC, `YYYY-MM-DDThh:mm:ssZ`) is sent only when it is in the future, so Mapbox's time-dependent durations match the trip. A past or current time is left out.
- **Cache key** for routes: origin and destination rounded to 4 decimals, load, **and the departure hour (UTC)**. The departure hour is in the key because `depart_at` changes the durations. TTL 1 h.
- **Three routes:** the primary request uses `alternatives=true` (at most 2 alternatives, sometimes none). If fewer than 3 come back, we request via-waypoint routes:
  - Via points sit at the fastest route's midpoint (by distance), offset perpendicular to the straight origin→destination line by 12% of the straight-line distance, then 25%. Order: 12% left, 12% right, 25% left, 25% right (left = left of the direction of travel).
  - The via point goes in the middle of the coordinates with `waypoints=0;2`, so it is not a stop and the route stays one leg. Via requests use `alternatives=false`.
  - At most 4 extra requests. `NoRoute`/`NoSegment` and upstream errors on an offset skip it.
  - A candidate is dropped if over 85% of its length lies within 2 km of **any existing route** (union, so a route stitched from two existing ones is not "distinct"). Measured on up to 200 evenly spaced samples against the other routes densified to 0.5 km, using a grid index.
  - Routes get ids A/B/C by duration, `source` `mapbox` or `via_waypoint`, and a label from the leg summaries. Mapbox writes them as "I 20 East, I 20", so each road is tidied ("I 20 East" → "I-20": interstates hyphenated, a trailing North/South/East/West(bound) dropped) and then de-duplicated. An empty summary falls back to "Route A". With fewer than 3 we return what we have, plus `fewer_than_three=true` and a `reason`.
  - Via routes are not limited in extra time or distance; ranking (risk first, then duration) decides whether a detour is worth it.

### Open-Meteo decisions (checked against the docs, Dec 2026)

- **Request:** `/v1/forecast` with comma-separated `latitude`/`longitude`, `hourly=wind_speed_10m,wind_gusts_10m,rain,showers,snowfall`, `wind_speed_unit=mph`, `precipitation_unit=inch`, `timezone=GMT`, `timeformat=unixtime`, `past_hours=2`, `forecast_hours=384` (the maximum, 16 days). Several locations come back as a JSON list in request order; one location comes back as an object. Errors are HTTP 400 with `{"error": true, "reason": ...}`.
- **Rates:** rain rate = `rain` + `showers` (Open-Meteo's `rain` excludes convective showers). Snow rate = `snowfall` (inches of snow, not water equivalent, as the brief's thresholds assume). Both are sums over the **preceding hour**, so they are used directly as in/hr. `wind_gusts_10m` is the preceding hour's maximum; `wind_speed_10m` is instantaneous.
- **ETA → forecast hour: round UP** to the next whole hour (14:20 → 15:00; exactly 14:00 stays 14:00), because the value stamped 15:00 covers 14:00–15:00, the time just before it.
- **Cells:** points are rounded to 0.1° (about 11 km, half-up) and each unique cell is fetched once, across all routes and the heatmap.
- **Cache:** each cell's hourly series for 30 min, keyed by cell and the current UTC hour. Only missing cells are fetched.
- **Fetching:** chunks of up to 100 locations, at most 4 requests in parallel, 15 s timeout. Measured: about 1.1–1.4 s and 106 KB (compressed) for 100 locations × 386 h when warm; cold starts take 4–6 s.
- **Missing data:** the last few hours of the 16-day range are null in practice. A null value at a needed hour, an ETA outside the series, timeouts, HTTP errors and malformed responses all raise `WeatherUnavailable` with a clear message. Missing data is never treated as Low.
- `get_samples([(lat, lon, eta), ...])` returns `WeatherSample`s in input order. `get_hourly_series(cells, start, hours)` returns `hours` consecutive samples per cell from the forecast hour covering `start`, for the heatmap.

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
  routing/           the app: urls.py, views.py, serializers.py, api_errors.py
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
    management/commands/try_routes.py       manual live check: routes
    management/commands/try_checkpoints.py  manual live check: checkpoints, weather, risk
    tests/           pytest tests (HTTP mocked with `responses`; conftest gives a fake token)
  pytest.ini
  requirements.txt
frontend/
  src/api.ts         backend client (base URL from VITE_API_BASE_URL)
  src/App.tsx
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
```

Frontend (from `frontend/`):

```powershell
npm run dev     # http://localhost:5173
npm run lint    # oxlint
npm run build   # type-check + production build
```
