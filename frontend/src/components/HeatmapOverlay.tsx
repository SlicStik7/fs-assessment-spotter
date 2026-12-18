import { useEffect, useMemo, useState } from 'react'
import { Layer, Source } from 'react-map-gl/maplibre'
import { fetchHeatmap } from '../api/client.ts'
import type { HeatmapResponse, PlanResponse } from '../api/types.ts'
import { formatForecastHour } from '../lib/format.ts'
import { heatmapGeoJson, heatmapPaint } from '../lib/heatmap.ts'

const PLAY_STEP_MS = 400

// MapLibre skips circles whose centre lies in an off-screen tile, which would cut holes in the
// heatmap when zoomed in. Tiles stop at zoom 1, where one tile holds all of North America.
const SOURCE_MAX_ZOOM = 1

interface Props {
  plan: PlanResponse
  /** The heatmap is drawn below this layer. */
  beforeId: string
}

/** The corridor's weather heatmap and its 0–48 h slider. Render inside <Map>, keyed by plan. */
export function HeatmapOverlay({ plan, beforeId }: Props) {
  const { heatmap, error, retry } = useHeatmap(plan)
  const [hour, setHour] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [visible, setVisible] = useState(true)

  // Uploaded once per plan; the slider only changes `paint`.
  const data = useMemo(() => heatmap && heatmapGeoJson(heatmap), [heatmap])
  const paint = useMemo(() => heatmapPaint(hour), [hour])
  const lastHour = heatmap ? heatmap.hours.length - 1 : 0

  useEffect(() => {
    if (!playing) return
    const timer = window.setTimeout(() => {
      setHour(hour + 1)
      if (hour + 1 >= lastHour) setPlaying(false)
    }, PLAY_STEP_MS)
    return () => window.clearTimeout(timer)
  }, [playing, hour, lastHour])

  function togglePlay() {
    if (!playing && hour >= lastHour) setHour(0)
    setPlaying(!playing)
  }

  function toggleVisible() {
    setVisible(!visible)
    setPlaying(false)
  }

  const label = heatmap ? formatForecastHour(hour, heatmap.hours[hour]) : ''

  return (
    <>
      {data && (
        <Source id="heatmap" type="geojson" data={data} maxzoom={SOURCE_MAX_ZOOM}>
          <Layer
            id="heatmap"
            type="circle"
            beforeId={beforeId}
            layout={{ visibility: visible ? 'visible' : 'none' }}
            paint={paint}
          />
        </Source>
      )}

      <div className="absolute right-3 bottom-10 left-3 z-10 rounded-md bg-white/95 px-3 py-2 font-sans text-xs text-slate-700 shadow-md ring-1 ring-black/5 sm:right-auto sm:bottom-3 sm:w-96">
        {heatmap ? (
          <>
            <div className="flex items-center justify-between gap-3">
              <label className="flex items-center gap-1.5 font-semibold">
                <input type="checkbox" checked={visible} onChange={toggleVisible} className="accent-sky-600" />
                Show heatmap
              </label>
              {visible && <span className="tabular-nums">{label}</span>}
            </div>
            {visible && (
              <div className="mt-1.5 flex items-center gap-2.5">
                <button
                  type="button"
                  onClick={togglePlay}
                  className="w-14 rounded bg-sky-600 py-1 font-medium text-white hover:bg-sky-700"
                >
                  {playing ? 'Pause' : 'Play'}
                </button>
                <input
                  type="range"
                  min={0}
                  max={lastHour}
                  step={1}
                  value={hour}
                  onChange={(event) => {
                    setPlaying(false)
                    setHour(Number(event.target.value))
                  }}
                  aria-label="Forecast hour"
                  aria-valuetext={label}
                  className="min-w-0 flex-1 accent-sky-600"
                />
              </div>
            )}
          </>
        ) : error ? (
          <div role="alert" className="flex items-center justify-between gap-3">
            <span>Weather heatmap unavailable: {error.message}</span>
            <button type="button" onClick={retry} className="font-semibold text-sky-700 hover:underline">
              Retry
            </button>
          </div>
        ) : (
          <p role="status">Loading weather heatmap…</p>
        )}
      </div>
    </>
  )
}

/** Fetch the heatmap for a plan. Both values are null while loading. */
function useHeatmap(plan: PlanResponse) {
  const [heatmap, setHeatmap] = useState<HeatmapResponse | null>(null)
  const [error, setError] = useState<Error | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const { depart_at, load_lb } = plan.request
    fetchHeatmap({ corridor: plan.corridor, depart_at, load_lb }, controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) setHeatmap(result)
      })
      .catch((caught) => {
        if (!controller.signal.aborted) setError(caught instanceof Error ? caught : new Error(String(caught)))
      })
    return () => controller.abort()
  }, [plan, attempt])

  function retry() {
    setError(null)
    setAttempt(attempt + 1)
  }

  return { heatmap, error, retry }
}
