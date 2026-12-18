// The one place for risk colours and labels. The map, the route cards and the heatmap all use these.
import type { ExpressionSpecification } from 'maplibre-gl'
import type { RiskLevel } from '../api/types.ts'

export interface RiskStyle {
  level: RiskLevel
  label: string
  /** Fill colour. */
  color: string
  /** Readable text on top of `color`. */
  textColor: string
}

export const RISK_STYLES: readonly RiskStyle[] = [
  { level: 0, label: 'Low', color: '#16a34a', textColor: '#ffffff' },
  { level: 1, label: 'Moderate', color: '#eab308', textColor: '#422006' },
  { level: 2, label: 'High', color: '#f97316', textColor: '#ffffff' },
  { level: 3, label: 'Severe', color: '#dc2626', textColor: '#ffffff' },
  { level: 4, label: 'No Travel', color: '#7e22ce', textColor: '#ffffff' },
]

/** Clamp any number to a valid level (out-of-range input never crashes the UI). */
export function toLevel(level: number): RiskLevel {
  if (!Number.isFinite(level)) return 0
  return Math.min(4, Math.max(0, Math.floor(level))) as RiskLevel
}

export function riskStyle(level: number): RiskStyle {
  return RISK_STYLES[toLevel(level)]
}

export function levelColor(level: number): string {
  return riskStyle(level).color
}

export function levelLabel(level: number): string {
  return riskStyle(level).label
}

/** MapLibre expression: the colour for the integer feature property `property`. */
export function levelColorExpression(property = 'level'): ExpressionSpecification {
  const [low, moderate, high, severe, noTravel] = RISK_STYLES.map((style) => style.color)
  return ['match', ['get', property], 0, low, 1, moderate, 2, high, 3, severe, 4, noTravel, low]
}
