import { describe, expect, it, vi } from 'vitest'
import { createApiClient } from './client'

describe('createApiClient', () => {
  it('sends typed query parameters and parses the JSON body', async () => {
    const fetch = vi.fn(
      async (_request: Request) =>
        new Response(JSON.stringify({ total: 0, items: [] }), {
          headers: { 'Content-Type': 'application/json' },
        }),
    )
    const client = createApiClient({ baseUrl: 'http://backend', fetch })

    const { data, error } = await client.GET('/api/transactions', {
      params: { query: { limit: 2, text: 'café' } },
    })

    expect(error).toBeUndefined()
    expect(data).toEqual({ total: 0, items: [] })
    const request = fetch.mock.calls[0][0]
    expect(request.url).toBe(
      'http://backend/api/transactions?limit=2&text=caf%C3%A9',
    )
  })
})
