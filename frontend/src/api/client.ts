import createClient, { type Client, type ClientOptions } from 'openapi-fetch'
import createQueryHooks from 'openapi-react-query'
import type { components, paths } from './schema'

// Generated from the backend: `pnpm generate:api` after `bank_poc.cli openapi`
export type Schemas = components['schemas']
export type ApiClient = Client<paths>
export type ApiHooks = ReturnType<typeof createApiHooks>

// Same origin by default: Vite (dev) and nginx (prod) proxy /api to the backend
export function createApiClient(options: ClientOptions = {}): ApiClient {
  return createClient<paths>({ baseUrl: '', ...options })
}

// TanStack Query hooks typed from the OpenAPI paths
export function createApiHooks(client: ApiClient) {
  return createQueryHooks(client)
}
