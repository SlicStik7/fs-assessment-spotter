import type { PlanRoute } from '../api/types.ts'
import { formatDateTime, formatDuration, formatMiles } from '../lib/format.ts'
import { RISK_STYLES } from '../lib/risk.ts'
import { LevelChip } from './LevelChip.tsx'

interface Props {
  route: PlanRoute
  selected: boolean
  onSelect: (id: string) => void
}

export function RouteCard({ route, selected, onSelect }: Props) {
  const { summary } = route
  return (
    <button
      type="button"
      onClick={() => onSelect(route.id)}
      aria-pressed={selected}
      className={`w-full rounded-lg border bg-white p-3 text-left shadow-sm transition-colors ${
        selected ? 'border-sky-500 ring-2 ring-sky-100' : 'border-slate-200 hover:border-slate-300'
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="text-xs text-slate-500">
            #{route.rank} · Route {route.id}
            {route.source === 'via_waypoint' && ' · alternative via waypoint'}
          </div>
          <div className="truncate font-semibold text-slate-900" title={route.label}>
            {route.label}
          </div>
        </div>
        {route.is_recommended && (
          <span className="shrink-0 rounded-full bg-emerald-600 px-2 py-0.5 text-xs font-semibold text-white">Recommended</span>
        )}
      </div>

      <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-sm">
        <Stat label="Distance" value={formatMiles(route.distance_miles)} />
        <Stat label="Driving" value={formatDuration(route.drive_seconds)} />
        <Stat label="Door to door" value={formatDuration(route.elapsed_seconds)} />
        <Stat label="Arrives" value={formatDateTime(route.arrive_at)} />
      </dl>

      <RiskBar milesByLevel={summary.miles_by_level} />

      <dl className="mt-2 grid grid-cols-4 gap-x-2 text-sm">
        <Stat label="Severe+" value={formatMiles(summary.severe_miles)} />
        <Stat label="High" value={formatMiles(summary.high_miles)} />
        <Stat label="Avg risk" value={summary.avg_risk.toFixed(2)} />
        <div>
          <dt className="text-xs text-slate-500">Max</dt>
          <dd>
            <LevelChip level={summary.max_level} />
          </dd>
        </div>
      </dl>
    </button>
  )
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="truncate font-medium text-slate-800">{value}</dd>
    </div>
  )
}

/** Miles at each level as one stacked bar. */
function RiskBar({ milesByLevel }: { milesByLevel: number[] }) {
  const total = milesByLevel.reduce((sum, miles) => sum + miles, 0)
  const description = RISK_STYLES.filter((style) => milesByLevel[style.level] > 0)
    .map((style) => `${style.label} ${formatMiles(milesByLevel[style.level])}`)
    .join(', ')
  return (
    <div
      role="img"
      aria-label={`Miles by risk: ${description}`}
      title={description}
      className="mt-3 flex h-2.5 overflow-hidden rounded-full bg-slate-100"
    >
      {total > 0 &&
        RISK_STYLES.map((style) =>
          milesByLevel[style.level] > 0 ? (
            <div
              key={style.level}
              style={{ width: `${(milesByLevel[style.level] / total) * 100}%`, backgroundColor: style.color }}
            />
          ) : null,
        )}
    </div>
  )
}
