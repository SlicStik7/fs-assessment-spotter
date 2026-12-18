# Weather-Aware Truck Routing

A React + Django app that helps a truck driver pick the safest route. Enter an origin, a destination, a departure time and a load weight. The app asks Mapbox for three route options, places checkpoints every 10, 25 or 50 miles, and looks up the forecast at each checkpoint **for the hour the truck will actually be there**, with driver breaks included. It then scores each checkpoint with the brief's wind, rain, snow and load rules, and recommends the route with the fewest Severe and High miles, using travel time as the final tie-breaker.

- **Live app:** https://fs-assessment-spotter-kappa.vercel.app
- **API:** https://fs-assessment-spotter-3wwq.onrender.com ([`/api/health/`](https://fs-assessment-spotter-3wwq.onrender.com/api/health/))
- **Walkthrough (Loom):** _TODO: Loom URL_

![Salt Lake City to Cheyenne: the recommended route coloured by weather risk, with checkpoints, the other two routes in grey, and the weather heatmap along all three at +24 h](docs/screenshot.png)

_Salt Lake City → Cheyenne, 35,000 lb. Route B wins on High miles (100 vs 150). The route colours show the weather at the truck's ETA; the heatmap shows the whole corridor at the slider's hour, here 24 h after departure, with No Travel patches (purple) around Laramie._

## Contents

- [Features](#features)
- [Architecture](#architecture)
- [How risk is calculated](#how-risk-is-calculated)
- [How the 3 routes are generated](#how-the-3-routes-are-generated)
- [APIs used](#apis-used)
- [Run locally](#run-locally)
- [Deployment](#deployment)
- [Known limitations](#known-limitations) and [What I'd do next](#what-id-do-next)
- [API contract](docs/API.md)

## Features

| The brief asks for | What the app does |
| --- | --- |
| Origin, destination, departure, load | Place autocomplete (US and Canada) or free text. Departure in the browser's local time, from 1 h ago up to 5 days ahead. Load from 1 to 80,000 lb. |
| 3 route options from a routing API | Mapbox Directions alternatives, topped up with via-waypoint detours when Mapbox returns fewer than 3 ([details](#how-the-3-routes-are-generated)). |
| Weather every 10 / 25 / 50 miles at the truck's ETA | Checkpoints at mile 0, every interval, and the destination. Each ETA uses Mapbox's drive time, plus hours-of-service breaks (on by default), and picks the forecast for that hour. |
| Risk from the threshold and load rules | Every checkpoint gets a level (Low → No Travel) and the reasons behind it, e.g. "Gusts 47.0 mph + 35,000 lb load → No Travel". |
| Recommend the best route (risk vs time) | Routes are ranked by Severe miles, High miles, average risk, then door-to-door time. The app explains why the winner beat the runner-up, and warns when every route crosses No Travel. |
| Routes, checkpoints, risk levels, ETAs, summaries on a map | Every route is on the map. The selected one is coloured segment by segment and its checkpoints are coloured dots. Route cards show distance, drive time, door-to-door time, arrival, a risk bar by mileage, Severe+ and High miles, and average and max risk. The checkpoint list shows ETA, weather and reasons, and clicking one flies the map to it. |
| Weather heatmap along the corridor, 0–48 h slider | A heatmap around all routes, loaded after the plan so the routes show first. The slider covers each hour from departure to +48 h in local time, with Play/Pause and a show/hide toggle. Colours are the same five risk colours as the routes ([details](#heatmap)). If it fails to load, a Retry button appears and the rest of the app keeps working. |

## Architecture

```mermaid
flowchart LR
    UI["React + MapLibre<br/>(Vercel)"] -->|"/api/plan, /api/heatmap,<br/>/api/geocode"| API["Django REST API<br/>(Render, gunicorn)"]
    API -->|"routes, geocoding<br/>(token stays on the server)"| MB["Mapbox<br/>Directions + Geocoding"]
    API -->|"hourly forecasts"| OM["Open-Meteo"]
    API <--> C[("File cache<br/>/tmp")]
    UI -->|"basemap tiles"| OFM["OpenFreeMap"]
```

The browser talks only to our API, so the Mapbox token never reaches it. All routing, weather and risk logic is plain, type-hinted Python in [`backend/routing/services/`](backend/routing/services/). The HTTP clients are kept separate from the logic, so the logic is unit-tested without the network. Views only validate input and call the services.

### What happens on `POST /api/plan/`

1. **Validate** the input: places, departure window, load and interval.
2. **Geocode** any typed place names (an autocomplete pick already has coordinates). Origin and destination less than 1 mile apart are rejected.
3. **Routes:** up to 3 options from Mapbox ([below](#how-the-3-routes-are-generated)).
4. **Checkpoints** along each route every 10, 25 or 50 miles, with drive time from Mapbox's per-segment durations and an ETA that includes HOS breaks.
5. **Weather:** every checkpoint of every route goes into **one** batched lookup. Points are grouped into 0.1° cells, and only cells not already cached are fetched from Open-Meteo (chunks of 100, 4 requests in parallel).
6. **Risk:** each checkpoint is classified, each route is summarised (miles per level, Severe+ miles, High miles, average risk), and the routes are ranked.
7. **Respond** with simplified geometry for the map, risk-coloured segments, checkpoints and a ~15 km "corridor" per route. The frontend sends the corridor back to `/api/heatmap/`. Responses are gzip-compressed (Chicago → Denver: 145 KB → 26 KB).

A warm plan takes about 4–6 s, mostly Mapbox. A cold one (empty cache, sleeping server) can take about 15 s.

## How risk is calculated

The logic is in [`backend/routing/services/risk.py`](backend/routing/services/risk.py) and tested in [`test_risk.py`](backend/routing/tests/test_risk.py), including every band edge.

### Thresholds per checkpoint

| Condition | Low | Moderate | High | Severe | No Travel |
| --- | --- | --- | --- | --- | --- |
| Wind (mph) | < 25 | 25 – < 35 | 35 – < 45 | 45 – < 55 | ≥ 55 |
| Rain (in/hr) | < 0.10 | 0.10 – < 0.25 | 0.25 – < 0.50 | 0.50 – 1.00 | > 1.00 |
| Snow (in/hr) | < 0.5 | 0.5 – < 1.0 | 1.0 – < 2.0 | 2.0 – 3.0 | > 3.0 |

### Load rules

- Wind ≥ 55 mph → **No Travel** for any load (already in the table).
- Wind 45 – < 55 mph and load **over** 30,000 lb → **No Travel**.
- Wind 35 – < 45 mph and load **over** 40,000 lb → **Severe**.

Load rules can only raise a level, never lower it. A load of exactly 30,000 or 40,000 lb does not trigger them.

### How the brief's ambiguities were resolved

- **Band edges: lower bounds are inclusive.** The brief lists 0.25 in/hr under both Moderate and High, so a value on an edge goes to the higher band (25 mph is Moderate). The exception is the top of Severe for rain and snow: the brief writes No Travel as strictly "> 1.00" and "> 3.0", so exactly 1.00 in/hr rain and 3.0 in/hr snow are still Severe.
- **Wind = the higher of gusts and sustained wind.** Gusts are what push a high-sided trailer over, so they are the conservative measure. Open-Meteo reports gusts as the previous hour's maximum but sustained wind at the hour itself, so gusts are occasionally *lower*. Taking the max means the wind value is never below the steady wind. One setting (`RISK_WIND_METRIC`) switches to sustained wind only.
- **A checkpoint's level is the worst of wind, rain and snow.** The response lists which factor(s) drove it, plus a readable reason for every factor above Low.
- **Each stretch between two checkpoints takes the worse of its two ends.** We don't know where between two samples the weather changes, so the conservative choice is to assume the worse one covers the whole stretch. Origin and destination are checkpoints too, so every mile is counted.
- **"Severe miles" means Severe *or worse*: it includes No Travel.** Otherwise a route with No Travel miles would look better on that key than one with Severe miles.
- **Ranking:** lower is better, compared in this order:
  1. contains any No Travel at all,
  2. Severe + No Travel miles,
  3. High miles,
  4. mileage-weighted average risk (levels 0–4),
  5. **door-to-door time**, breaks included, because that is when the truck actually arrives.

  Miles are rounded to whole miles and average risk to 2 decimals before comparing, so floating-point noise never picks the winner. If every route has No Travel, the best one is still shown, with "consider delaying departure".
- **Hours of service (simplified US rules):** a 30-minute break after 8 h of driving, and a 10 h off-duty reset after 11 h, which restarts both counts. Breaks are taken only if driving continues past the limit. A 15 h drive is therefore 8 h + 30 min + 3 h + 10 h + 4 h. The breaks move later checkpoints' ETAs, and so their weather. HOS can be switched off per request. Not modelled: the 14 h window, 60/70 h weekly limits, sleeper-berth splits, and fuel or inspection stops.
- **ETA → forecast hour: round up.** Open-Meteo's 15:00 value covers 14:00–15:00 (rain and snow are that hour's totals, gusts its maximum). A truck at a checkpoint at 14:20 therefore uses the 15:00 value; exactly 14:00 uses 14:00.
- **Weather cells of 0.1° (about 11 km).** Checkpoints are snapped to a 0.1° grid and each cell is fetched once, shared by all routes, the heatmap and later requests (cached 30 min). The forecast models behind it run at roughly 3–25 km, so finer sampling would add requests more than information.
- **Missing data is an error, never "Low".** If the forecast has a gap at a needed hour, the API says weather is unavailable rather than guessing.

### Heatmap

`POST /api/heatmap/` scores up to 250 grid points within 60 km of the routes, for each of 49 hours. The heatmap needs a smooth colour scale, not 5 steps, so each value also gets its position inside its band. Examples: wind 30 mph is halfway through Moderate, 1.5; 40 mph with a load over 40,000 lb is Severe, 3.5. The worst factor wins, and `floor(score)` is always the level.

On the map ([`heatmap.ts`](frontend/src/lib/heatmap.ts), [`HeatmapOverlay.tsx`](frontend/src/components/HeatmapOverlay.tsx)):

- **Colours follow the score, not point density.** MapLibre's built-in `heatmap` layer adds up overlapping points, so many Low points close together would look Severe. We draw one soft-edged circle per grid point instead, and interpolate its colour between the risk colours. Scores under 0.3 are transparent.
- **The slider never re-uploads data.** Each point carries all 49 scores, and moving the slider only changes which one the layer's colour and opacity read. No request is sent either.

## How the 3 routes are generated

Logic in [`directions.py`](backend/routing/services/directions.py), tested in [`test_directions.py`](backend/routing/tests/test_directions.py).

1. **Mapbox Directions** (`mapbox/driving`) with `alternatives=true` returns the fastest route plus up to 2 alternatives, but often only 0 or 1.
2. **Via-waypoint fill.** If fewer than 3 come back, we force detours through a point beside the fastest route's midpoint, offset perpendicular to the straight line by 12% of the trip's length, then 25%. We try left and right of the direction of travel each time. The via point is a pass-through waypoint, not a stop. The two 12% requests go out in parallel, then the two 25% ones only if still needed: at most 4 extra requests.
3. **Distinctness check.** A candidate is dropped if more than 85% of it lies within 2 km of the routes we already have. This compares it against the union of those routes, so a route stitched together from two existing ones doesn't count as new.
4. Routes are labelled by their main roads ("I-80, I-76") and lettered A/B/C by duration. If even the detours can't produce 3 distinct roads, as on some short trips, we return the ones we have and say why.

**Truck weight:** each request sends `max_weight` = load + 35,000 lb tare (in metric tons, capped at Mapbox's 100 t), so Mapbox avoids roads with posted weight limits. A future departure time is sent as `depart_at`, so durations match that time of day.

## APIs used

| Service | Used for | Free tier |
| --- | --- | --- |
| [Mapbox Directions](https://docs.mapbox.com/api/navigation/directions/) | Route options, per-segment distance and duration | 100,000 requests/month ([pricing](https://www.mapbox.com/pricing)) |
| [Mapbox Geocoding v6](https://docs.mapbox.com/api/search/geocoding/) | Autocomplete and typed place names (US and Canada) | 100,000 requests/month |
| [Open-Meteo Forecast](https://open-meteo.com/en/docs) | Hourly wind, gusts, rain, showers and snowfall, 16 days ahead | No key. Non-commercial use only. 10,000 calls/day, 5,000/hour, 600/minute ([terms](https://open-meteo.com/en/terms)). Each location in a batch counts. |
| [OpenFreeMap](https://openfreemap.org/) | Basemap tiles (Positron style) | Free, no key |

To stay within the limits, routes are cached for 1 h, geocoding for 24 h and weather cells for 30 min. Weather points are de-duplicated into 0.1° cells, and the heatmap is capped at 250 grid points.

## Run locally

Requires Python 3.13 (`.python-version`), Node 20.19+ or 22.12+, and a [Mapbox access token](https://account.mapbox.com/) (the default public token is enough). Commands are for Windows PowerShell, from the repository root.

### Backend: http://localhost:8000

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
# Generate a SECRET_KEY and paste it into .env, then set MAPBOX_TOKEN:
.\.venv\Scripts\python.exe -c "from django.core.management.utils import get_random_secret_key as k; print(k())"
.\.venv\Scripts\python.exe manage.py runserver
```

Check http://localhost:8000/api/health/, which should return `{"status": "ok"}`. There is also a live check from the command line:

```powershell
.\.venv\Scripts\python.exe manage.py try_plan "Salt Lake City, UT" "Cheyenne, WY" --load 35000 --interval 25
```

### Frontend: http://localhost:5173

```powershell
cd frontend
npm install
npm run dev
```

### Tests

```powershell
# from backend/: 359 tests, HTTP mocked, no token or network needed
.\.venv\Scripts\python.exe -m pytest

# from frontend/: 28 vitest tests, oxlint, then type-check + production build
npm test
npm run lint
npm run build
```

Run `npm test` from PowerShell rather than Git Bash: on Windows, vitest fails when the drive letter's case differs (`/f/...`).

### Environment variables

| Variable | App | Purpose |
| --- | --- | --- |
| `SECRET_KEY` | backend | Django secret key (required) |
| `DEBUG` | backend | `True` locally. Anything else, or unset, means `False`. |
| `ALLOWED_HOSTS` | backend | Comma-separated host names. On Render, the service's own host name is added automatically. |
| `CORS_ALLOWED_ORIGINS` | backend | Comma-separated origins allowed to call the API, e.g. the Vercel URL |
| `MAPBOX_TOKEN` | backend | Mapbox token. Server-side only, never sent to the browser. |
| `VITE_API_BASE_URL` | frontend | API base URL, no trailing slash (default `http://localhost:8000`). Read at **build** time. |

Both apps document their variables in `.env.example`. The backend reads `backend/.env`; real environment variables take precedence.

## Deployment

- **Backend: Render (free web service).** Root directory `backend`. Build command `pip install -r requirements.txt && python manage.py collectstatic --noinput`. Start command `gunicorn config.wsgi -c gunicorn.conf.py`: 2 workers × 4 threads, 60 s timeout, bound to `$PORT`. Health check path (optional) `/api/health/`. In production, `DEBUG` is off, HTTPS is detected through Render's proxy header, and the cache is a file cache in `/tmp` that all workers share.
- **Frontend: Vercel.** Root directory `frontend`, Vite preset. `vercel.json` sends every path to `index.html`. Set `VITE_API_BASE_URL` to the Render URL **before** building, and add the Vercel URL to the backend's `CORS_ALLOWED_ORIGINS`.
- **Cold starts.** Render's free plan sleeps after 15 minutes without traffic, and the first request then takes about a minute. The app shows a "Waking up the server" banner while that happens. The file cache is also emptied on every sleep and deploy, so the first plan afterwards is slower (about 15 s).

## Known limitations

- **Not a truck routing profile.** `mapbox/driving` is a car profile. `max_weight` only avoids roads with posted weight limits, and Mapbox's coverage of those varies by region. It doesn't know truck routes, low bridges, hazmat restrictions or truck speed limits, so drive times are car times.
- **Simplified HOS.** See above: no 14 h window, weekly limits or sleeper splits, and no stops for fuel, meals or inspections.
- **Weather is a model forecast at 0.1°**, hourly. It doesn't cover ice, freezing rain, fog or visibility, which the brief's rules leave out too. Mountain passes can be worse than their cell's average.
- **Free tiers.** Open-Meteo's free API is for non-commercial use, and Render's free plan sleeps. A plan runs inside one HTTP request (no background job), so an empty cache plus a sleeping server means a long first wait.
- **Detours are geometric.** Via-waypoints are placed by distance, not by knowing where the other highways are. On some trips they return a near-duplicate, which is dropped, so fewer than 3 routes come back.

## What I'd do next

1. **A real truck-routing API** (HERE, TomTom or Trimble truck profiles): height, axle weight, hazmat and truck-legal roads, with truck speeds.
2. **Full HOS rules:** the 14 h on-duty window, 60/70 h weekly limits and 34 h restart, sleeper-berth splits, and planned fuel and rest stops at real truck stops.
3. **A commercial weather plan** with road-weather fields (ice, visibility, road surface temperature) and NWS alerts along the route.
4. **"When should I leave?"** Re-run the plan for several departure times and suggest the earliest one without Severe miles. The weather is already cached for 16 days, so this is cheap.
5. **Operations:** a paid instance (no sleep) with Redis for the cache, an uptime check, and end-to-end browser tests (Playwright) of the plan flow.

## API contract

Requests, responses and error codes are in **[docs/API.md](docs/API.md)**. Design decisions, with the reasoning behind each, are recorded in [CLAUDE.md](CLAUDE.md).
