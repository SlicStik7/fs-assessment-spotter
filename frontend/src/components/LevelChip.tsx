import { riskStyle } from '../lib/risk.ts'

export function LevelChip({ level }: { level: number }) {
  const style = riskStyle(level)
  return (
    <span
      className="inline-block shrink-0 rounded-full px-2 py-0.5 text-xs font-semibold whitespace-nowrap"
      style={{ backgroundColor: style.color, color: style.textColor }}
    >
      {style.label}
    </span>
  )
}
