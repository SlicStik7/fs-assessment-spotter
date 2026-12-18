import { describe, expect, it } from 'vitest'
import { levelColor, levelColorExpression, levelLabel, RISK_STYLES, riskStyle, toLevel } from './risk.ts'

describe('risk styles', () => {
  it('has the agreed colour and label for each level', () => {
    expect(RISK_STYLES.map((style) => [style.level, style.label, style.color])).toEqual([
      [0, 'Low', '#16a34a'],
      [1, 'Moderate', '#eab308'],
      [2, 'High', '#f97316'],
      [3, 'Severe', '#dc2626'],
      [4, 'No Travel', '#7e22ce'],
    ])
  })

  it('looks up by level', () => {
    expect(levelColor(3)).toBe('#dc2626')
    expect(levelLabel(4)).toBe('No Travel')
    expect(riskStyle(1).textColor).toBe('#422006')
  })

  it('clamps out-of-range and fractional levels', () => {
    expect(toLevel(-1)).toBe(0)
    expect(toLevel(7)).toBe(4)
    expect(toLevel(2.99)).toBe(2)
    expect(toLevel(Number.NaN)).toBe(0)
  })
})

describe('levelColorExpression', () => {
  it('maps each level to its colour with Low as the fallback', () => {
    expect(levelColorExpression('level')).toEqual([
      'match',
      ['get', 'level'],
      0, '#16a34a',
      1, '#eab308',
      2, '#f97316',
      3, '#dc2626',
      4, '#7e22ce',
      '#16a34a',
    ])
  })
})
