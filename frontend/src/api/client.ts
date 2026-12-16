import createClient, { type ClientOptions } from 'openapi-fetch'
import type { components, paths } from './schema'

// Generated from the backend: `pnpm generate:api` after `bank_poc.cli openapi`
export type Schemas = components['schemas']

// Same origin by default: Vite proxies /api to the backend in development
export function createApiClient(options: ClientOptions = {}) {
  return createClient<paths>({ baseUrl: '', ...options })
}

export const api = createApiClient()
