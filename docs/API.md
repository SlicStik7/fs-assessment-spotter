# API contract

The Django API the React app calls. JSON in, JSON out; no auth. Responses are gzip-compressed when the client accepts it.
Base URL: `http://localhost:8000` locally, the Render service URL when hosted.

Levels are integers everywhere: `0` Low, `1` Moderate, `2` High, `3` Severe, `4` No Travel.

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

Any status other than 200 returns `{"error": {"code": "...", "message": "...", "fields"?: {"path": ["..."]}}}`. `fields` is present only for validation errors; nested paths are joined by dots (`origin.lat`). Messages are written for the end user.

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

Unknown URLs and unexpected crashes outside the API views use the same shape. No traceback and no token ever reach the client.

### Other endpoints

- `GET /api/health/` → `{"status": "ok"}`
- `GET /api/geocode/?q=…` (3–256 characters) → `[{"name", "full_address", "lat", "lon"}]`, US and Canada, up to 5
