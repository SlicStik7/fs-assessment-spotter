// Pure helpers for the weather heatmap: API response → GeoJSON, and the paint for one forecast hour.
import type { FeatureCollection, Point } from 'geojson'
import type { CircleLayerSpecification } from 'maplibre-gl'
import type { HeatmapResponse } from '../api/types.ts'
import { RISK_STYLES } from './risk.ts'

/** Circle radius as a share of the lattice spacing: over 0.5, so neighbours overlap and blend. */
const RADIUS_SPACINGS = 0.8
const OPACITY = 0.45
const BLUR = 0.6
/** Scores below this are calm enough to leave the basemap clear. */
const MIN_VISIBLE_SCORE = 0.3

/** MapLibre's world is 512 px wide at zoom 0 and doubles with every zoom level. */
const PIXELS_PER_DEGREE_Z0 = 512 / 360
const MAX_ZOOM = 24

/** `r0`: circle radius in pixels at zoom 0. `s0`…`s48`: the risk score at each forecast hour. */
export type HeatmapProperties = Record<string, number>

/** One feature per grid point, holding every hour, so changing the hour never needs new data. */
export function heatmapGeoJson({ points, scores, spacing_deg }: HeatmapResponse): FeatureCollection<Point, HeatmapProperties> {
  return {
    type: 'FeatureCollection',
    features: points.map(([lon, lat], i) => {
      const properties: HeatmapProperties = { r0: radiusAtZoom0(lat, spacing_deg) }
      scores[i].forEach((score, hour) => {
        properties[`s${hour}`] = score
      })
      return { type: 'Feature', properties, geometry: { type: 'Point', coordinates: [lon, lat] } }
    }),
  }
}

/** Web Mercator stretches distances by 1 / cos(latitude), so the same real radius needs more pixels further north. */
function radiusAtZoom0(lat: number, spacingDeg: number): number {
  return (RADIUS_SPACINGS * spacingDeg * PIXELS_PER_DEGREE_Z0) / Math.cos((lat * Math.PI) / 180)
}

/** Circle paint for one forecast hour. Only the colour and the opacity depend on the hour. */
export function heatmapPaint(hour: number): NonNullable<CircleLayerSpecification['paint']> {
  const score = `s${hour}`
  return {
    // The score runs 0–4 like the levels, so each whole number gets exactly that level's colour.
    'circle-color': ['interpolate', ['linear'], ['get', score], ...RISK_STYLES.flatMap(({ level, color }) => [level, color])],
    'circle-opacity': ['step', ['get', score], 0, MIN_VISIBLE_SCORE, OPACITY],
    'circle-blur': BLUR,
    'circle-radius': [
      'interpolate',
      ['exponential', 2],
      ['zoom'],
      0,
      ['get', 'r0'],
      MAX_ZOOM,
      ['*', ['get', 'r0'], 2 ** MAX_ZOOM],
    ],
  }
}
