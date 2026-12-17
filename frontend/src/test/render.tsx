import { render } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { createApiClient } from '@/api/client'
import { AppProviders } from '@/App'
import { createQueryClient } from '@/lib/queryClient'
import { routes } from '@/routes'
import { bankStatus, categories, page } from './fixtures'
import { mockApi, type Handlers } from './mockApi'

// What the layout loads on every page
const LAYOUT_HANDLERS: Handlers = {
  'GET /api/bank/status': bankStatus(),
  'GET /api/review': page([]),
  'GET /api/categories': categories,
}

// The whole app (router, providers, layout) against a fake backend
export function renderApp(path: string, handlers: Handlers = {}) {
  const api = mockApi({ ...LAYOUT_HANDLERS, ...handlers })
  const queryClient = createQueryClient()
  const defaults = queryClient.getDefaultOptions()
  queryClient.setDefaultOptions({
    ...defaults,
    queries: { ...defaults.queries, retry: false },
  })
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  const user = userEvent.setup()
  render(
    <AppProviders
      queryClient={queryClient}
      apiClient={createApiClient({ baseUrl: 'http://test', fetch: api.fetch })}
    >
      <RouterProvider router={router} />
    </AppProviders>,
  )
  return { api, router, user }
}
