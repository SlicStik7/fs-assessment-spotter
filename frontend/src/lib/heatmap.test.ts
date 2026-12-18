import { describe, expect, it } from 'vitest'
import type { HeatmapResponse } from '../api/types.ts'
import { heatmapGeoJson, heatmapPaint } from './heatmap.ts'

const response: HeatmapResponse = {
  hours: Array.from({ length: 49 }, (_, hour) => 1797660000 + hour * 3600),
  points: [
    [-105, 0],
    [-104.75, 60],
  ],
  scores: [Array.from({ length: 49 }, (_, hour) => hour / 100), Array.from({ length: 49 }, () => 4)],
  levels: [Array.from({ length: 49 }, () => 0 as const), Array.from({ length: 49 }, () => 4 as const)],
  spacing_deg: 0.25,
}

describe('heatmapGeoJson', () => {
  const { features } = heatmapGeoJson(response)

  it('makes one point feature per grid point, in order', () => {
    expect(features.map((feature) => feature.geometry)).toEqual([
      { type: 'Point', coordinates: [-105, 0] },
      { type: 'Point', coordinates: [-104.75, 60] },
    ])
  })

  it('flattens all 49 hourly scores into s0…s48', () => {
    expect(features[0].properties).toMatchObject({ s0: 0, s6: 0.06, s48: 0.48 })
    expect(features[0].properties).not.toHaveProperty('s49')
    expect(features[1].properties.s48).toBe(4)
  })

  it('gives a radius of 0.8 × the spacing, corrected for the Mercator stretch', () => {
    expect(features[0].properties.r0).toBeCloseTo((0.8 * 0.25 * 512) / 360, 6)
    expect(features[1].properties.r0).toBeCloseTo(2 * features[0].properties.r0, 6) // 1 / cos 60° = 2
  })
})

describe('heatmapPaint', () => {
  it('gives each whole score the colour of that risk level', () => {
    expect(heatmapPaint(6)['circle-color']).toEqual([
      'interpolate',
      ['linear'],
      ['get', 's6'],
      0, '#16a34a',
      1, '#eab308',
      2, '#f97316',
      3, '#dc2626',
      4, '#7e22ce',
    ])
  })

  it('hides scores under 0.3', () => {
    expect(heatmapPaint(0)['circle-opacity']).toEqual(['step', ['get', 's0'], 0, 0.3, 0.45])
  })

  it('changes only the colour and the opacity between hours', () => {
    const { 'circle-color': colorA, 'circle-opacity': opacityA, ...restA } = heatmapPaint(0)
    const { 'circle-color': colorB, 'circle-opacity': opacityB, ...restB } = heatmapPaint(48)
    expect(colorA).not.toEqual(colorB)
    expect(opacityA).not.toEqual(opacityB)
    expect(restA).toEqual(restB)
  })
})
