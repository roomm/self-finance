import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { addMonths, currentMonth } from '@/lib/format'
import { category } from '@/test/fixtures'
import { Reply, type ApiCall } from '@/test/mockApi'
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
  'GET /api/dashboard/insights': null,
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

  it('shows the selected month total in the first KPI', async () => {
    const { user } = renderApp('/', {
      ...handlers,
      'GET /api/dashboard/balances': ({ query }: ApiCall) => {
        const to = query.get('to_month') ?? month
        return [
          { month: addMonths(to, -1), total: '300', accounts: [] },
          {
            month: to,
            total: to === month ? '1234.56' : '-50',
            accounts: [],
          },
        ]
      },
    })
    const label = await screen.findByText('Saldo total')
    const card = label.closest<HTMLElement>('[data-slot="card"]')
    if (!card) throw new Error('No balance card')
    expect(card.parentElement?.firstElementChild).toBe(card)
    expect(await within(card).findByText(money('1.234,56'))).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Mes anterior' }))
    expect(await screen.findByText(money('-50,00'))).toBeInTheDocument()
  })

  it('does not show a zero balance when the balance request fails', async () => {
    renderApp('/', {
      ...handlers,
      'GET /api/dashboard/balances': new Reply(500, { detail: 'Error' }),
    })
    const label = await screen.findByText('Saldo total')
    const card = label.closest<HTMLElement>('[data-slot="card"]')
    if (!card) throw new Error('No balance card')
    expect(await within(card).findByText('No disponible')).toBeInTheDocument()
  })

  it('generates insights only on request for the selected month', async () => {
    const { api, user } = renderApp('/', {
      ...handlers,
      'POST /api/dashboard/insights': {
        month,
        generated_at: '2026-03-15T12:00:00Z',
        summary: 'Resumen generado',
        recommendations: ['Revisar los gastos'],
      },
    })
    expect(api.callsTo('POST /api/dashboard/insights')).toHaveLength(0)
    await user.click(
      await screen.findByRole('button', { name: 'Generar resumen' }),
    )
    expect(await screen.findByText('Resumen generado')).toBeInTheDocument()
    expect(screen.getByText('Revisar los gastos')).toBeInTheDocument()
    expect(
      api.callsTo('POST /api/dashboard/insights')[0].query.get('month'),
    ).toBe(month)
    await user.click(screen.getByRole('button', { name: 'Mes anterior' }))
    expect(screen.queryByText('Resumen generado')).not.toBeInTheDocument()
    expect(api.callsTo('POST /api/dashboard/insights')).toHaveLength(1)
    await user.click(
      await screen.findByRole('button', { name: 'Generar resumen' }),
    )
    await waitFor(() =>
      expect(api.callsTo('POST /api/dashboard/insights')).toHaveLength(2),
    )
    expect(
      api.callsTo('POST /api/dashboard/insights')[1].query.get('month'),
    ).toBe(addMonths(month, -1))
  })

  it('shows an error when insights cannot be generated', async () => {
    const { user } = renderApp('/', {
      ...handlers,
      'POST /api/dashboard/insights': new Reply(503, {
        detail: 'IA no configurada',
      }),
    })
    await user.click(
      await screen.findByRole('button', { name: 'Generar resumen' }),
    )
    expect(await screen.findByText('IA no configurada')).toBeInTheDocument()
  })

  it('loads the saved summary and keeps it if replacement fails', async () => {
    const saved = {
      month,
      generated_at: '2026-03-15T12:00:00Z',
      summary: 'Resumen guardado',
      recommendations: ['Recomendación guardada'],
    }
    const { user, api } = renderApp('/', {
      ...handlers,
      'GET /api/dashboard/insights': saved,
      'POST /api/dashboard/insights': new Reply(502, {
        detail: 'No se pudo reemplazar',
      }),
    })
    expect(await screen.findByText('Resumen guardado')).toBeInTheDocument()
    expect(screen.getByText('Recomendación guardada')).toBeInTheDocument()
    expect(api.callsTo('POST /api/dashboard/insights')).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: 'Reemplazar resumen' }))
    expect(await screen.findByText('No se pudo reemplazar')).toBeInTheDocument()
    expect(screen.getByText('Resumen guardado')).toBeInTheDocument()
  })

  it('replaces the saved summary on request', async () => {
    let saved = {
      month,
      generated_at: '2026-03-15T12:00:00Z',
      summary: 'Resumen anterior',
      recommendations: ['Recomendación anterior'],
    }
    const { user, api } = renderApp('/', {
      ...handlers,
      'GET /api/dashboard/insights': () => saved,
      'POST /api/dashboard/insights': () => {
        saved = {
          ...saved,
          summary: 'Resumen nuevo',
          recommendations: ['Recomendación nueva'],
        }
        return saved
      },
    })
    expect(await screen.findByText('Resumen anterior')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Reemplazar resumen' }))
    expect(await screen.findByText('Resumen nuevo')).toBeInTheDocument()
    expect(screen.getByText('Recomendación nueva')).toBeInTheDocument()
    expect(screen.queryByText('Resumen anterior')).not.toBeInTheDocument()
    expect(api.callsTo('POST /api/dashboard/insights')).toHaveLength(1)
  })

  it('does not replace a summary before confirming whether one is saved', async () => {
    renderApp('/', {
      ...handlers,
      'GET /api/dashboard/insights': new Reply(500, {
        detail: 'Error al cargar',
      }),
    })
    expect(await screen.findByText('Error al cargar')).toBeInTheDocument()
    expect(
      screen.queryByRole('button', {
        name: /Generar resumen|Reemplazar resumen/,
      }),
    ).not.toBeInTheDocument()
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
