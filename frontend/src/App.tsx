import { useCallback, useEffect, useRef, useState } from 'react'
import { fetchHealth, planTrip } from './api/client.ts'
import type { PlanRequest, PlanResponse } from './api/types.ts'
import { CheckpointList } from './components/CheckpointList.tsx'
import { PlanForm } from './components/PlanForm.tsx'
import { RecommendationBanner } from './components/RecommendationBanner.tsx'
import { RouteCard } from './components/RouteCard.tsx'
import { type FocusedCheckpoint, RouteMap } from './components/RouteMap.tsx'

const WAKE_BANNER_AFTER_MS = 3000

export default function App() {
  const waking = useServerWake()
  const [plan, setPlan] = useState<PlanResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<Error | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [focused, setFocused] = useState<FocusedCheckpoint | null>(null)
  const inflight = useRef<AbortController | null>(null)

  const submit = useCallback(async (request: PlanRequest) => {
    inflight.current?.abort()
    const controller = new AbortController()
    inflight.current = controller
    setLoading(true)
    setError(null)
    try {
      const result = await planTrip(request, controller.signal)
      setPlan(result)
      setSelectedId(result.recommended_route_id)
      setFocused(null)
    } catch (caught) {
      if (controller.signal.aborted) return
      setError(caught instanceof Error ? caught : new Error(String(caught)))
    } finally {
      if (inflight.current === controller) setLoading(false)
    }
  }, [])

  const selectRoute = useCallback((id: string) => {
    setSelectedId(id)
    setFocused(null)
  }, [])

  const selectedRoute = plan?.routes.find((route) => route.id === selectedId) ?? null

  return (
    <div className="flex h-dvh flex-col text-slate-800 md:flex-row">
      <aside className="order-2 flex-1 overflow-y-auto border-slate-200 bg-slate-50 md:order-1 md:w-[400px] md:flex-none md:border-r">
        <div className="space-y-5 p-4">
          <header>
            <h1 className="text-lg font-semibold text-slate-900">Weather-Aware Truck Routing</h1>
            <p className="text-xs text-slate-500">Three routes, weather at your ETA, and the safest pick.</p>
          </header>

          {waking && (
            <p role="status" className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
              Waking up the server (free hosting) — first request may take up to a minute.
            </p>
          )}

          <PlanForm loading={loading} error={error} onSubmit={submit} />

          {plan ? (
            <>
              <RecommendationBanner plan={plan} />
              <section className="space-y-2">
                <h2 className="text-sm font-semibold text-slate-900">Routes</h2>
                {plan.routes.map((route) => (
                  <RouteCard key={route.id} route={route} selected={route.id === selectedId} onSelect={selectRoute} />
                ))}
              </section>
              {selectedRoute && (
                <CheckpointList
                  route={selectedRoute}
                  focusedIndex={focused?.index ?? null}
                  onFocus={(index) => setFocused({ index, fly: true })}
                />
              )}
            </>
          ) : (
            !loading && <p className="text-sm text-slate-500">Enter a trip or try an example.</p>
          )}
        </div>
      </aside>

      <main className="order-1 h-[45dvh] shrink-0 md:order-2 md:h-auto md:flex-1">
        <RouteMap
          plan={plan}
          selectedRoute={selectedRoute}
          focused={focused}
          onSelectRoute={selectRoute}
          onFocusCheckpoint={setFocused}
        />
      </main>
    </div>
  )
}

/** True while /api/health/ has taken longer than 3 s (a free host waking up). */
function useServerWake(): boolean {
  const [waking, setWaking] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    const timer = window.setTimeout(() => setWaking(true), WAKE_BANNER_AFTER_MS)
    fetchHealth(controller.signal)
      .catch(() => {
        // An unreachable server shows up as an error on the first plan instead.
      })
      .finally(() => {
        window.clearTimeout(timer)
        if (!controller.signal.aborted) setWaking(false)
      })
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [])
  return waking
}
