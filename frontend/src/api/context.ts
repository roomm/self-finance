import { createContext, useContext } from 'react'
import type { ApiClient, ApiHooks } from './client'

export interface ApiContextValue {
  client: ApiClient
  $api: ApiHooks
}

export const ApiContext = createContext<ApiContextValue | null>(null)

export function useApi(): ApiContextValue {
  const value = useContext(ApiContext)
  if (value === null) {
    throw new Error('useApi must be used inside <ApiProvider>')
  }
  return value
}
