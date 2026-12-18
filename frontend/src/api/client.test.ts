import { describe, expect, it } from 'vitest'
import { toApiError } from './client.ts'

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

describe('toApiError', () => {
  it('reads our error shape, including field errors', async () => {
    const error = await toApiError(
      json(400, {
        error: {
          code: 'invalid_request',
          message: 'Origin: Give lat and lon, or a query.',
          fields: { 'origin.lat': ['Give lat and lon, or a query.'], load_lb: ['Too heavy.'] },
        },
      }),
    )
    expect(error.status).toBe(400)
    expect(error.code).toBe('invalid_request')
    expect(error.message).toBe('Origin: Give lat and lon, or a query.')
    expect(error.fieldErrors('origin')).toEqual(['Give lat and lon, or a query.'])
    expect(error.fieldErrors('load_lb')).toEqual(['Too heavy.'])
    expect(error.fieldErrors('destination')).toEqual([])
  })

  it('has no field errors when the body has none', async () => {
    const error = await toApiError(json(503, { error: { code: 'weather_busy', message: 'Weather service is busy.' } }))
    expect(error.code).toBe('weather_busy')
    expect(error.fields).toEqual({})
  })

  it('falls back to a generic error for a body that is not ours', async () => {
    const error = await toApiError(new Response('<html>Bad gateway</html>', { status: 502 }))
    expect(error.status).toBe(502)
    expect(error.code).toBe('http_error')
    expect(error.message).toContain('HTTP 502')
  })
})
