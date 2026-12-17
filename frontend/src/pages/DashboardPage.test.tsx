import { screen, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { addMonths, currentMonth } from '@/lib/format'
import { category } from '@/test/fixtures'
import type { ApiCall } from '@/test/mockApi'
import { renderApp } from '@/test/render'

const month = currentMonth()

function monthly({ query }: ApiCall) {
  const to = query.get('to_month') ?? month
  return [
    { month: addMonths(to, -1), income: '2000', expenses: '1000', net: '1000' },
    { month: to, income: '2500', expenses: '1500', net: '1000' },
  ]
}

const handlers = {
  'GET /api/dashboard/monthly': monthly,
  'GET /api/dashboard/categories': [
    { category: category(1), total: '300', count: 4 },
    { category: null, total: '100', count: 1 },
  ],
  'GET /api/dashboard/trends': [],
  'GET /api/budgets/status': { month, items: [] },
  'GET /api/dashboard/balances': [],
}

const money = (text: string) => new RegExp(text.replace('.', '\\.') + '\\s€')

describe('DashboardPage', () => {
  it('shows the month KPIs against the previous month', async () => {
    renderApp('/', handlers)
    expect(await screen.findByText(money('2.500,00'))).toBeInTheDocument()
    expect(screen.getByText(/\+25\s%\svs\. mes anterior/)).toBeInTheDocument()
    expect(screen.getByText(money('1.500,00'))).toBeInTheDocument()
    expect(screen.getByText(/40\s% de los ingresos/)).toBeInTheDocument()
    expect(screen.getByText('Sin presupuestos este mes')).toBeInTheDocument()
  })

  it('links each category to its transactions in the month', async () => {
    renderApp('/', handlers)
    const home = await screen.findByRole('link', { name: /Hogar/ })
    expect(home.getAttribute('href')).toMatch(
      new RegExp(
        `category_id=1&date_from=${month}-01&date_to=${month}-\\d\\d$`,
      ),
    )
    expect(
      screen.getByRole('link', { name: /Sin categoría/ }).getAttribute('href'),
    ).toContain('uncategorized=true')
  })

  it('loads the balances of the last 12 months', async () => {
    const { api } = renderApp('/', handlers)
    expect(await screen.findByText('Evolución del saldo')).toBeInTheDocument()
    expect(
      await screen.findByText('No hay movimientos para calcular el saldo.'),
    ).toBeInTheDocument()
    expect(
      api
        .callsTo('GET /api/dashboard/balances')
        .map((call) => call.query.get('from_month')),
    ).toContain(addMonths(month, -11))
  })

  it('loads the previous month', async () => {
    const { api, user } = renderApp('/', handlers)
    await user.click(
      await screen.findByRole('button', { name: 'Mes anterior' }),
    )
    const previous = addMonths(month, -1)
    await waitFor(() =>
      expect(
        api
          .callsTo('GET /api/dashboard/categories')
          .map((call) => call.query.get('from_month')),
      ).toContain(previous),
    )
  })
})
