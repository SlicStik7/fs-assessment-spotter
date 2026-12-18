import type { FeatureCollection, LineString, Point } from 'geojson'
import maplibreWorkerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url'
import { useEffect, useMemo, useRef, useState } from 'react'
import Map, {
  type CircleLayerSpecification,
  Layer,
  type LineLayerSpecification,
  type MapLayerMouseEvent,
  type MapRef,
  Marker,
  NavigationControl,
  Popup,
  Source,
} from 'react-map-gl/maplibre'
import type { Checkpoint, LonLat, PlanResponse, PlanRoute } from '../api/types.ts'
import { formatDateTime } from '../lib/format.ts'
import { levelColorExpression } from '../lib/risk.ts'
import { HeatmapOverlay } from './HeatmapOverlay.tsx'
import { LevelChip } from './LevelChip.tsx'
import { RiskLegend } from './RiskLegend.tsx'

// maplibre-gl 6 looks for its worker next to its own module, which neither Vite's dev pre-bundle
// nor the production build provides: ship the worker as an asset and point maplibre at it.
// Loaded lazily, so the 1 MB library stays out of the main chunk.
const maplibre = import('maplibre-gl').then((module) => {
  module.setWorkerUrl(maplibreWorkerUrl)
  return module
})

// Free vector basemap, no key needed.
const MAP_STYLE = 'https://tiles.openfreemap.org/styles/positron'
const CONTINENTAL_US: [LonLat, LonLat] = [
  [-125, 24],
  [-66.5, 49.5],
]
// Extra room at the bottom for the heatmap panel.
const FIT_PADDING = { top: 48, bottom: 112, left: 48, right: 48 }

const ROUTES_OTHER = 'routes-other' // the lowest of our line layers: the heatmap goes below it
const ROUTE_HIT = 'route-hit'
const CHECKPOINTS = 'checkpoints'
const INTERACTIVE_LAYERS = [ROUTE_HIT, CHECKPOINTS]

// Layer styles without a source: each <Layer> takes its parent <Source>.
type LineLayer = Omit<LineLayerSpecification, 'source'>
type CircleLayer = Omit<CircleLayerSpecification, 'source'>

const otherRoutesLayer: LineLayer = {
  id: ROUTES_OTHER,
  type: 'line',
  layout: { 'line-cap': 'round', 'line-join': 'round' },
  paint: { 'line-color': '#64748b', 'line-width': 3, 'line-opacity': 0.7 },
}
// Wide invisible line so the thin grey routes are easy to click.
const routeHitLayer: LineLayer = {
  id: ROUTE_HIT,
  type: 'line',
  paint: { 'line-color': '#000000', 'line-width': 16, 'line-opacity': 0 },
}
const selectedCasingLayer: LineLayer = {
  id: 'selected-casing',
  type: 'line',
  layout: { 'line-cap': 'round', 'line-join': 'round' },
  paint: { 'line-color': '#ffffff', 'line-width': 8 },
}
const selectedLayer: LineLayer = {
  id: 'selected-risk',
  type: 'line',
  layout: { 'line-cap': 'round', 'line-join': 'round' },
  paint: { 'line-color': levelColorExpression('level'), 'line-width': 5 },
}
const checkpointLayer: CircleLayer = {
  id: CHECKPOINTS,
  type: 'circle',
  paint: {
    'circle-radius': ['interpolate', ['linear'], ['zoom'], 4, 4, 9, 7],
    'circle-color': levelColorExpression('level'),
    'circle-stroke-color': '#ffffff',
    'circle-stroke-width': 1.5,
  },
}

export interface FocusedCheckpoint {
  index: number
  /** Fly the map to it (a click in the list), or just open the popup (a click on the map). */
  fly: boolean
}

interface Props {
  plan: PlanResponse | null
  selectedRoute: PlanRoute | null
  focused: FocusedCheckpoint | null
  onSelectRoute: (id: string) => void
  onFocusCheckpoint: (focus: FocusedCheckpoint | null) => void
}

export function RouteMap({ plan, selectedRoute, focused, onSelectRoute, onFocusCheckpoint }: Props) {
  const mapRef = useRef<MapRef>(null)
  const [hovering, setHovering] = useState(false)

  // GeoJSON is rebuilt only when its own data changes, never on hover or popup changes.
  const routesData = useMemo(() => (plan ? routeLines(plan.routes) : null), [plan])
  const segmentsData = useMemo(() => (selectedRoute ? riskSegmentLines(selectedRoute) : null), [selectedRoute])
  const checkpointsData = useMemo(() => (selectedRoute ? checkpointPoints(selectedRoute.checkpoints) : null), [selectedRoute])

  // Fit all routes after each plan; fit the selected route when the user picks another one.
  const fittedPlan = useRef<PlanResponse | null>(null)
  useEffect(() => {
    if (!plan || !mapRef.current) return
    const newPlan = fittedPlan.current !== plan
    fittedPlan.current = plan
    const routes = newPlan || !selectedRoute ? plan.routes : [selectedRoute]
    mapRef.current.fitBounds(boundsOf(routes.flatMap((route) => route.geometry)), {
      padding: FIT_PADDING,
      duration: 800,
    })
  }, [plan, selectedRoute])

  const focusedCheckpoint = focused && selectedRoute ? selectedRoute.checkpoints[focused.index] : undefined

  useEffect(() => {
    if (!focused?.fly || !focusedCheckpoint || !mapRef.current) return
    const map = mapRef.current
    map.flyTo({ center: [focusedCheckpoint.lon, focusedCheckpoint.lat], zoom: Math.max(map.getZoom(), 8), essential: true })
  }, [focused, focusedCheckpoint])

  function onClick(event: MapLayerMouseEvent) {
    const feature = event.features?.[0]
    if (feature?.layer.id === CHECKPOINTS) {
      onFocusCheckpoint({ index: Number(feature.properties.index), fly: false })
    } else if (feature?.layer.id === ROUTE_HIT) {
      onSelectRoute(String(feature.properties.id))
    } else {
      onFocusCheckpoint(null)
    }
  }

  return (
    <div className="relative h-full w-full">
      <Map
        ref={mapRef}
        mapLib={maplibre}
        initialViewState={{ bounds: CONTINENTAL_US, fitBoundsOptions: { padding: 24 } }}
        mapStyle={MAP_STYLE}
        style={{ width: '100%', height: '100%' }}
        attributionControl={{ compact: true }}
        interactiveLayerIds={INTERACTIVE_LAYERS}
        cursor={hovering ? 'pointer' : 'grab'}
        onMouseEnter={() => setHovering(true)}
        onMouseLeave={() => setHovering(false)}
        onClick={onClick}
      >
        <NavigationControl position="top-right" showCompass={false} />

        {routesData && (
          <Source id="routes" type="geojson" data={routesData}>
            <Layer {...otherRoutesLayer} filter={['!=', ['get', 'id'], selectedRoute?.id ?? '']} />
            <Layer {...routeHitLayer} filter={['!=', ['get', 'id'], selectedRoute?.id ?? '']} />
          </Source>
        )}
        {segmentsData && (
          <Source id="selected-route" type="geojson" data={segmentsData}>
            <Layer {...selectedCasingLayer} />
            <Layer {...selectedLayer} />
          </Source>
        )}
        {checkpointsData && (
          <Source id="checkpoints" type="geojson" data={checkpointsData}>
            <Layer {...checkpointLayer} />
          </Source>
        )}
        {plan && <HeatmapOverlay key={plan.meta.generated_at} plan={plan} beforeId={ROUTES_OTHER} />}

        {plan && (
          <>
            <PlaceMarker label="Start" title={plan.request.origin.name} lon={plan.request.origin.lon} lat={plan.request.origin.lat} />
            <PlaceMarker
              label="End"
              title={plan.request.destination.name}
              lon={plan.request.destination.lon}
              lat={plan.request.destination.lat}
            />
          </>
        )}

        {focusedCheckpoint && (
          <Popup
            longitude={focusedCheckpoint.lon}
            latitude={focusedCheckpoint.lat}
            anchor="bottom"
            offset={10}
            closeOnClick={false}
            maxWidth="300px"
            onClose={() => onFocusCheckpoint(null)}
          >
            <CheckpointPopup checkpoint={focusedCheckpoint} />
          </Popup>
        )}
      </Map>

      <div className="pointer-events-none absolute top-3 left-3">
        <RiskLegend />
      </div>
    </div>
  )
}

function PlaceMarker({ label, title, lon, lat }: { label: string; title: string; lon: number; lat: number }) {
  return (
    <Marker longitude={lon} latitude={lat} anchor="bottom">
      <div title={title} className="flex flex-col items-center">
        <span className="rounded bg-slate-900 px-1.5 py-0.5 text-[11px] font-semibold text-white shadow">{label}</span>
        <span className="h-2 w-0.5 bg-slate-900" />
        <span className="h-2.5 w-2.5 rounded-full border-2 border-white bg-slate-900 shadow" />
      </div>
    </Marker>
  )
}

function CheckpointPopup({ checkpoint }: { checkpoint: Checkpoint }) {
  const { weather, risk } = checkpoint
  return (
    <div className="space-y-1.5 text-xs text-slate-700">
      <div className="flex items-center justify-between gap-3 pr-4">
        <span className="text-sm font-semibold text-slate-900">Mile {Math.round(checkpoint.miles)}</span>
        <LevelChip level={risk.level} />
      </div>
      <div>{formatDateTime(checkpoint.eta)}</div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
        <dt className="text-slate-500">Wind</dt>
        <dd>
          {weather.wind_mph.toFixed(1)} mph, gusts {weather.gust_mph.toFixed(1)} mph
        </dd>
        <dt className="text-slate-500">Rain</dt>
        <dd>{weather.rain_in_hr.toFixed(2)} in/hr</dd>
        <dt className="text-slate-500">Snow</dt>
        <dd>{weather.snow_in_hr.toFixed(2)} in/hr</dd>
      </dl>
      {risk.reasons.length > 0 && (
        <ul className="list-disc space-y-0.5 pl-4">
          {risk.reasons.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      )}
    </div>
  )
}

function routeLines(routes: PlanRoute[]): FeatureCollection<LineString, { id: string }> {
  return {
    type: 'FeatureCollection',
    features: routes.map((route) => ({
      type: 'Feature',
      properties: { id: route.id },
      geometry: { type: 'LineString', coordinates: route.geometry },
    })),
  }
}

function riskSegmentLines(route: PlanRoute): FeatureCollection<LineString, { level: number }> {
  return {
    type: 'FeatureCollection',
    features: route.risk_segments.map((segment) => ({
      type: 'Feature',
      properties: { level: segment.level },
      geometry: { type: 'LineString', coordinates: segment.coordinates },
    })),
  }
}

function checkpointPoints(checkpoints: Checkpoint[]): FeatureCollection<Point, { index: number; level: number }> {
  return {
    type: 'FeatureCollection',
    features: checkpoints.map((cp) => ({
      type: 'Feature',
      properties: { index: cp.index, level: cp.risk.level },
      geometry: { type: 'Point', coordinates: [cp.lon, cp.lat] },
    })),
  }
}

function boundsOf(points: LonLat[]): [LonLat, LonLat] {
  let [west, south, east, north] = [Infinity, Infinity, -Infinity, -Infinity]
  for (const [lon, lat] of points) {
    west = Math.min(west, lon)
    east = Math.max(east, lon)
    south = Math.min(south, lat)
    north = Math.max(north, lat)
  }
  return [
    [west, south],
    [east, north],
  ]
}
