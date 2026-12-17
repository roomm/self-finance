import type { RouteObject } from 'react-router'
import { AppLayout } from '@/components/layout/AppLayout'
import { NotFoundPage } from '@/pages/NotFoundPage'

// Pages load on demand so the charts library is only fetched by the dashboard
export const routes: RouteObject[] = [
  {
    path: '/',
    element: <AppLayout />,
    children: [
      {
        index: true,
        lazy: async () => ({
          Component: (await import('@/pages/DashboardPage')).DashboardPage,
        }),
      },
      {
        path: 'transactions',
        lazy: async () => ({
          Component: (await import('@/pages/TransactionsPage'))
            .TransactionsPage,
        }),
      },
      {
        path: 'review',
        lazy: async () => ({
          Component: (await import('@/pages/ReviewPage')).ReviewPage,
        }),
      },
      {
        path: 'budgets',
        lazy: async () => ({
          Component: (await import('@/pages/BudgetsPage')).BudgetsPage,
        }),
      },
      {
        path: 'goals',
        lazy: async () => ({
          Component: (await import('@/pages/GoalsPage')).GoalsPage,
        }),
      },
      {
        path: 'rules',
        lazy: async () => ({
          Component: (await import('@/pages/RulesPage')).RulesPage,
        }),
      },
      {
        path: 'settings',
        lazy: async () => ({
          Component: (await import('@/pages/SettingsPage')).SettingsPage,
        }),
      },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
]
