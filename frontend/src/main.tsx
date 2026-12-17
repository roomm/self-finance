import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { createBrowserRouter, RouterProvider } from 'react-router'
import { createApiClient } from '@/api/client'
import { AppProviders } from '@/App'
import { createQueryClient } from '@/lib/queryClient'
import { routes } from '@/routes'
import './index.css'

const router = createBrowserRouter(routes)

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <AppProviders
      queryClient={createQueryClient()}
      apiClient={createApiClient()}
    >
      <RouterProvider router={router} />
    </AppProviders>
  </StrictMode>,
)
