// Types that mirror the "API contract" section of CLAUDE.md. Change both together.

/** Risk level: 0 Low, 1 Moderate, 2 High, 3 Severe, 4 No Travel. */
export type RiskLevel = 0 | 1 | 2 | 3 | 4

export type IntervalMiles = 10 | 25 | 50

/** [lon, lat] */
export type LonLat = [number, number]

export type RiskFactor = 'wind' | 'rain' | 'snow'

// --- POST /api/plan/ -----------------------------------------------------------

/** A place picked from autocomplete. */
export interface PlaceCoords {
  lat: number
  lon: number
  name?: string
}

/** Free text, geocoded by the server (first result). */
export interface PlaceQuery {
  query: string
}

export type PlaceInput = PlaceCoords | PlaceQuery

export interface PlanRequest {
  origin: PlaceInput
  destination: PlaceInput
  /** ISO 8601 with an offset; now − 1 h … now + 5 days. */
  depart_at: string
  /** Whole pounds, 1–80,000. */
  load_lb: number
  interval_miles: IntervalMiles
  apply_hos: boolean
}

export interface ResolvedPlace {
  name: string
  lat: number
  lon: number
}

export interface PlanRequestEcho {
  origin: ResolvedPlace
  destination: ResolvedPlace
  depart_at: string
  load_lb: number
  interval_miles: IntervalMiles
  apply_hos: boolean
}

export interface RouteSummary {
  /** Index = level: Low, Moderate, High, Severe, No Travel. */
  miles_by_level: [number, number, number, number, number]
  /** Severe + No Travel miles. */
  severe_miles: number
  high_miles: number
  /** Mileage-weighted, 0–4. */
  avg_risk: number
  max_level: RiskLevel
  has_no_travel: boolean
}

export interface RiskSegment {
  start_mi: number
  end_mi: number
  level: RiskLevel
  coordinates: LonLat[]
}

export interface CheckpointWeather {
  wind_mph: number
  gust_mph: number
  rain_in_hr: number
  snow_in_hr: number
}

export interface CheckpointRisk {
  level: RiskLevel
  label: string
  /** After the load rules. */
  wind_level: RiskLevel
  rain_level: RiskLevel
  snow_level: RiskLevel
  drivers: RiskFactor[]
  /** Worst first. */
  reasons: string[]
}

export interface Checkpoint {
  index: number
  miles: number
  lat: number
  lon: number
  eta: string
  drive_seconds: number
  elapsed_seconds: number
  weather: CheckpointWeather
  risk: CheckpointRisk
}

export interface PlanRoute {
  /** A/B/C by Mapbox duration (not by rank). */
  id: string
  label: string
  source: 'mapbox' | 'via_waypoint'
  rank: number
  is_recommended: boolean
  distance_miles: number
  /** Driving only. */
  drive_seconds: number
  /** Door to door, HOS breaks included when applied. */
  elapsed_seconds: number
  arrive_at: string
  summary: RouteSummary
  /** Simplified for the map. */
  geometry: LonLat[]
  risk_segments: RiskSegment[]
  checkpoints: Checkpoint[]
}

export interface PlanResponse {
  request: PlanRequestEcho
  recommended_route_id: string
  recommendation_reason: string
  travel_advised: boolean
  warning: string | null
  fewer_than_three: boolean
  fewer_than_three_reason: string | null
  /** Rank order: routes[0] is the recommendation. */
  routes: PlanRoute[]
  /** Per route (rank order), about every 15 km. Send to /api/heatmap/. */
  corridor: LonLat[][]
  meta: {
    generated_at: string
    wind_metric: 'gusts' | 'sustained'
    hos_applied: boolean
    level_labels: string[]
    timing_ms: { routing: number; weather: number; total: number }
  }
}

// --- POST /api/heatmap/ --------------------------------------------------------

export interface HeatmapRequest {
  corridor: LonLat[][]
  depart_at: string
  load_lb: number
}

export interface HeatmapResponse {
  /** 49 unix timestamps (s). */
  hours: number[]
  /** [lon, lat], sorted by lat then lon. */
  points: LonLat[]
  /** Per point: 49 scores, 0.0–4.0. */
  scores: number[][]
  /** Per point: 49 levels; floor(score) == level. */
  levels: RiskLevel[][]
  spacing_deg: number
}

// --- Other endpoints -------------------------------------------------------------

export interface GeocodeResult {
  name: string
  full_address: string
  lat: number
  lon: number
}

export interface HealthResponse {
  status: string
}

// --- Errors ------------------------------------------------------------------------

export interface ApiErrorBody {
  error: {
    code: string
    message: string
    /** Validation errors only: path ("origin.lat") → messages. */
    fields?: Record<string, string[]>
  }
}
