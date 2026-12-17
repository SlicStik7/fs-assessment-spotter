import { useEffect, useState } from 'react'
import { API_BASE_URL, fetchHealth, type HealthResponse } from './api.ts'

type HealthState =
  | { kind: 'loading' }
  | { kind: 'ok'; data: HealthResponse }
  | { kind: 'error'; message: string }

// Placeholder page: proves the frontend can reach the backend.
export default function App() {
  const [health, setHealth] = useState<HealthState>({ kind: 'loading' })

  useEffect(() => {
    const controller = new AbortController()
    fetchHealth(controller.signal)
      .then((data) => setHealth({ kind: 'ok', data }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setHealth({ kind: 'error', message: error instanceof Error ? error.message : String(error) })
      })
    return () => controller.abort()
  }, [])

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-100 p-6 text-slate-800">
      <section className="w-full max-w-md rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <h1 className="text-xl font-semibold text-slate-900">Weather-Aware Truck Routing</h1>
        <p className="mt-1 text-sm text-slate-500">Backend connectivity check</p>

        <dl className="mt-6 space-y-3 text-sm">
          <div className="flex items-center justify-between gap-4">
            <dt className="text-slate-500">API</dt>
            <dd className="font-mono">{API_BASE_URL}/api/health/</dd>
          </div>
          <div className="flex items-center justify-between gap-4">
            <dt className="text-slate-500">Result</dt>
            <dd>
              {health.kind === 'loading' && <span className="text-slate-500">Checking…</span>}
              {health.kind === 'ok' && (
                <span
                  data-testid="health-result"
                  className="rounded-full bg-emerald-100 px-3 py-1 font-mono text-emerald-800"
                >
                  {JSON.stringify(health.data)}
                </span>
              )}
              {health.kind === 'error' && (
                <span className="rounded-full bg-red-100 px-3 py-1 text-red-800">{health.message}</span>
              )}
            </dd>
          </div>
        </dl>
      </section>
    </main>
  )
}
