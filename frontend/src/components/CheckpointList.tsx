import { useEffect, useRef, useState } from 'react'
import type { PlanRoute } from '../api/types.ts'
import { formatDateTime, formatMiles } from '../lib/format.ts'
import { LevelChip } from './LevelChip.tsx'

interface Props {
  route: PlanRoute
  focusedIndex: number | null
  onFocus: (index: number) => void
}

export function CheckpointList({ route, focusedIndex, onFocus }: Props) {
  const [moderatePlus, setModeratePlus] = useState(false)
  const focusedRow = useRef<HTMLLIElement>(null)
  const rows = moderatePlus ? route.checkpoints.filter((cp) => cp.risk.level >= 1) : route.checkpoints

  // A checkpoint clicked on the map scrolls into view in the list.
  useEffect(() => {
    focusedRow.current?.scrollIntoView({ block: 'nearest' })
  }, [focusedIndex])

  return (
    <section>
      <div className="mb-2 flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-slate-900">
          Checkpoints · Route {route.id}
          <span className="ml-1 font-normal text-slate-500">({route.checkpoints.length})</span>
        </h2>
        <label className="flex cursor-pointer items-center gap-1.5 text-xs text-slate-600">
          <input
            type="checkbox"
            checked={moderatePlus}
            onChange={(event) => setModeratePlus(event.target.checked)}
            className="accent-sky-600"
          />
          Moderate+ only
        </label>
      </div>
      {rows.length === 0 ? (
        <p className="rounded-md bg-slate-50 px-3 py-2 text-sm text-slate-500">No checkpoints above Low on this route.</p>
      ) : (
        <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white">
          {rows.map((cp) => (
            <li key={cp.index} ref={cp.index === focusedIndex ? focusedRow : undefined}>
              <button
                type="button"
                onClick={() => onFocus(cp.index)}
                className={`grid w-full grid-cols-[3.5rem_1fr_auto] items-center gap-x-2 px-3 py-2 text-left text-sm hover:bg-slate-50 ${
                  cp.index === focusedIndex ? 'bg-sky-50' : ''
                }`}
              >
                <span className="font-medium text-slate-800 tabular-nums">{formatMiles(cp.miles)}</span>
                <span className="min-w-0 truncate text-slate-700">{formatDateTime(cp.eta)}</span>
                <LevelChip level={cp.risk.level} />
                {cp.risk.reasons.length > 0 && (
                  <span className="col-span-2 col-start-2 mt-0.5 text-xs text-slate-500">{cp.risk.reasons.join(' · ')}</span>
                )}
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
