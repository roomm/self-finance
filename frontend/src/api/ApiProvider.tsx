import { useMemo, type ReactNode } from 'react'
import { createApiHooks, type ApiClient } from './client'
import { ApiContext } from './context'

export function ApiProvider({
  client,
  children,
}: {
  client: ApiClient
  children: ReactNode
}) {
  const value = useMemo(
    () => ({ client, $api: createApiHooks(client) }),
    [client],
  )
  return <ApiContext value={value}>{children}</ApiContext>
}
