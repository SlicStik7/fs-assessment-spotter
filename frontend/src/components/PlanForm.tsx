import { type FormEvent, useEffect, useState } from 'react'
import { ApiError } from '../api/client.ts'
import type { IntervalMiles, PlanRequest } from '../api/types.ts'
import { localInputToIso, nextWholeHourInput } from '../lib/format.ts'
import { emptyPlace, type PlaceValue, toPlaceInput } from '../lib/place.ts'
import { inputClass } from '../lib/styles.ts'
import { FieldErrors, PlaceField } from './PlaceField.tsx'

const INTERVALS: IntervalMiles[] = [10, 25, 50]
const FORM_FIELDS = ['origin', 'destination', 'depart_at', 'load_lb', 'interval_miles', 'apply_hos']

const EXAMPLES = [
  { label: 'Chicago → Denver', origin: 'Chicago, IL', destination: 'Denver, CO' },
  { label: 'Salt Lake City → Cheyenne', origin: 'Salt Lake City, UT', destination: 'Cheyenne, WY' },
]

interface Props {
  loading: boolean
  error: ApiError | Error | null
  onSubmit: (request: PlanRequest) => void
}

export function PlanForm({ loading, error, onSubmit }: Props) {
  const [origin, setOrigin] = useState<PlaceValue>(emptyPlace)
  const [destination, setDestination] = useState<PlaceValue>(emptyPlace)
  const [departure, setDeparture] = useState(() => nextWholeHourInput())
  const [load, setLoad] = useState('35000')
  const [intervalMiles, setIntervalMiles] = useState<IntervalMiles>(25)
  const [applyHos, setApplyHos] = useState(true)
  // Problems caught before sending, by field; they replace the server's errors for that field.
  const [localErrors, setLocalErrors] = useState<Record<string, string>>({})

  const apiError = error instanceof ApiError ? error : null
  const fieldErrors = (path: string) =>
    localErrors[path] ? [localErrors[path]] : (apiError?.fieldErrors(path) ?? [])
  // Show the general message unless every problem is already shown next to its field.
  const allInline =
    apiError?.code === 'invalid_request' &&
    Object.keys(apiError.fields).length > 0 &&
    Object.keys(apiError.fields).every((key) => FORM_FIELDS.includes(key.split('.')[0]))

  function submit(event: FormEvent) {
    event.preventDefault()
    const departAt = localInputToIso(departure)
    const problems: Record<string, string> = {}
    if (!origin.text.trim()) problems.origin = 'Enter a place, or pick a suggestion.'
    if (!destination.text.trim()) problems.destination = 'Enter a place, or pick a suggestion.'
    if (!departAt) problems.depart_at = 'Enter a departure date and time.'
    setLocalErrors(problems)
    if (!departAt || Object.keys(problems).length > 0) return
    onSubmit({
      origin: toPlaceInput(origin),
      destination: toPlaceInput(destination),
      depart_at: departAt,
      // Sent as typed; the server checks it is a whole number from 1 to 80,000.
      load_lb: load.trim() === '' ? Number.NaN : Number(load),
      interval_miles: intervalMiles,
      apply_hos: applyHos,
    })
  }

  function clearLocalError(path: string) {
    setLocalErrors(({ [path]: _cleared, ...rest }) => rest)
  }

  function fillExample(example: (typeof EXAMPLES)[number]) {
    setOrigin({ text: example.origin, picked: null })
    setDestination({ text: example.destination, picked: null })
    setLocalErrors({})
  }

  const departureErrors = fieldErrors('depart_at')

  return (
    <form onSubmit={submit} noValidate>
      <fieldset disabled={loading} className="space-y-4">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="text-slate-500">Try:</span>
          {EXAMPLES.map((example) => (
            <button
              key={example.label}
              type="button"
              onClick={() => fillExample(example)}
              className="rounded-full border border-slate-300 bg-white px-2.5 py-1 font-medium text-slate-700 hover:border-sky-400 hover:text-sky-700 disabled:opacity-50"
            >
              {example.label}
            </button>
          ))}
        </div>

        <PlaceField
          label="Origin"
          value={origin}
          onChange={(value) => {
            setOrigin(value)
            clearLocalError('origin')
          }}
          errors={fieldErrors('origin')}
          placeholder="City or address"
        />
        <PlaceField
          label="Destination"
          value={destination}
          onChange={(value) => {
            setDestination(value)
            clearLocalError('destination')
          }}
          errors={fieldErrors('destination')}
          placeholder="City or address"
        />

        <div>
          <label htmlFor="departure" className="mb-1 block text-xs font-medium text-slate-600">
            Departure (your local time)
          </label>
          <input
            id="departure"
            type="datetime-local"
            value={departure}
            onChange={(event) => setDeparture(event.target.value)}
            aria-invalid={departureErrors.length > 0}
            className={inputClass(departureErrors.length > 0)}
          />
          <FieldErrors errors={departureErrors} />
        </div>

        <div className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-3">
          <div>
            <label htmlFor="load" className="mb-1 block text-xs font-medium text-slate-600">
              Load (lb)
            </label>
            <input
              id="load"
              type="number"
              inputMode="numeric"
              min={1}
              max={80000}
              step={1000}
              value={load}
              onChange={(event) => setLoad(event.target.value)}
              aria-invalid={fieldErrors('load_lb').length > 0}
              className={inputClass(fieldErrors('load_lb').length > 0)}
            />
            <FieldErrors errors={fieldErrors('load_lb')} />
          </div>
          <div>
            <span id="interval-label" className="mb-1 block text-xs font-medium text-slate-600">
              Checkpoint every
            </span>
            <div role="radiogroup" aria-labelledby="interval-label" className="inline-flex rounded-md border border-slate-300 bg-slate-100 p-0.5">
              {INTERVALS.map((miles) => (
                <button
                  key={miles}
                  type="button"
                  role="radio"
                  aria-checked={intervalMiles === miles}
                  onClick={() => setIntervalMiles(miles)}
                  className={`rounded px-3 py-1.5 text-sm ${
                    intervalMiles === miles ? 'bg-white font-semibold text-slate-900 shadow-sm' : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  {miles} mi
                </button>
              ))}
            </div>
            <FieldErrors errors={fieldErrors('interval_miles')} />
          </div>
        </div>

        <div>
          <label className="flex w-fit cursor-pointer items-center gap-2 text-sm text-slate-700">
            <input
              type="checkbox"
              checked={applyHos}
              onChange={(event) => setApplyHos(event.target.checked)}
              className="peer sr-only"
            />
            <span className="relative h-5 w-9 rounded-full bg-slate-300 transition-colors peer-checked:bg-sky-600 peer-focus-visible:ring-2 peer-focus-visible:ring-sky-300 after:absolute after:top-0.5 after:left-0.5 after:h-4 after:w-4 after:rounded-full after:bg-white after:shadow after:transition-transform peer-checked:after:translate-x-4" />
            Include driver breaks (HOS)
          </label>
          <FieldErrors errors={fieldErrors('apply_hos')} />
        </div>

        {error && !allInline && (
          <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
            {error.message}
          </p>
        )}

        <button
          type="submit"
          className="w-full rounded-md bg-sky-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-sky-700 disabled:cursor-wait disabled:bg-sky-400"
        >
          {loading ? <PlanningLabel /> : 'Plan routes'}
        </button>
      </fieldset>
    </form>
  )
}

/** "Planning routes… 6s", counting from when it mounts. */
function PlanningLabel() {
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    const started = Date.now()
    const timer = window.setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 250)
    return () => window.clearInterval(timer)
  }, [])
  return (
    <span aria-live="polite">
      Planning routes… {seconds}s
    </span>
  )
}
