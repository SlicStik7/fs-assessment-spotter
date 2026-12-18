import { RISK_STYLES } from '../lib/risk.ts'

export function RiskLegend() {
  return (
    <div className="rounded-md bg-white/95 px-2.5 py-2 text-xs shadow-md ring-1 ring-black/5">
      <div className="mb-1 font-semibold text-slate-700">Weather risk</div>
      <ul className="space-y-0.5">
        {RISK_STYLES.map((style) => (
          <li key={style.level} className="flex items-center gap-1.5 text-slate-700">
            <span className="h-2.5 w-4 rounded-sm" style={{ backgroundColor: style.color }} />
            {style.label}
          </li>
        ))}
      </ul>
    </div>
  )
}
