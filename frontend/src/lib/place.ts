import type { GeocodeResult, PlaceInput } from '../api/types.ts'

/** What the user typed, and the suggestion they picked (cleared as soon as they type again). */
export interface PlaceValue {
  text: string
  picked: GeocodeResult | null
}

export const emptyPlace: PlaceValue = { text: '', picked: null }

/** Coordinates when a suggestion was picked, otherwise the text for the server to geocode. */
export function toPlaceInput(value: PlaceValue): PlaceInput {
  if (value.picked) return { lat: value.picked.lat, lon: value.picked.lon, name: value.picked.name }
  return { query: value.text.trim() }
}

