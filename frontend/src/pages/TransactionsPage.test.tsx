import { screen, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { page, transaction } from '@/test/fixtures'
import { renderApp } from '@/test/render'

const handlers = {
  'GET /api/transactions': page(
    [
      transaction(),
      transaction({
        id: 2,
        amount: '2500.00',
        description: 'NOMINA EMPRESA',
        counterparty: null,
        category: null,
      }),
    ],
    120,
  ),
  'PUT /api/transactions/{transaction_id}/category': {
    transaction_id: 1,
    category_id: 3,
    category_path: 'Ocio',
    source: 'manual',
    confidence: null,
    confirmed: true,
  },
}

describe('TransactionsPage', () => {
  it('lists the transactions with the filters from the URL', async () => {
    const { api } = renderApp(
      '/transactions?category_id=2&date_from=2026-07-01',
      handlers,
    )
    expect(
      await screen.findByText('COMPRA MERCADONA VALENCIA'),
    ).toBeInTheDocument()
    expect(screen.getByText('Sin categoría', { selector: 'span' }))
    expect(screen.getByText('1–2 de 120')).toBeInTheDocument()
    const [call] = api.callsTo('GET /api/transactions')
    expect(Object.fromEntries(call.query)).toEqual({
      category_id: '2',
      date_from: '2026-07-01',
      limit: '50',
      offset: '0',
    })
    expect(screen.getByRole('link', { name: 'Exportar CSV' })).toHaveAttribute(
      'href',
      '/api/transactions/export?date_from=2026-07-01&category_id=2',
    )
  })

  it('searches after the user stops typing', async () => {
    const { api, router, user } = renderApp('/transactions?page=2', handlers)
    await user.type(await screen.findByLabelText('Buscar'), 'mercadona')
    const searches = () =>
      api.callsTo('GET /api/transactions').map((call) => call.query.get('text'))
    await waitFor(() => expect(searches()).toContain('mercadona'))
    expect(searches()).not.toContain('m')
    expect(router.state.location.search).toBe('?text=mercadona')
  })

  it('changes the category of a transaction', async () => {
    const { api, user } = renderApp('/transactions', handlers)
    await user.click(
      await screen.findByRole('button', {
        name: 'Cambiar la categoría de COMPRA MERCADONA VALENCIA',
      }),
    )
    await user.click(await screen.findByRole('option', { name: 'Ocio' }))
    await waitFor(() =>
      expect(
        api.callsTo('PUT /api/transactions/{transaction_id}/category'),
      ).toHaveLength(1),
    )
    const [call] = api.callsTo(
      'PUT /api/transactions/{transaction_id}/category',
    )
    expect(call.path).toBe('/api/transactions/1/category')
    expect(call.body).toEqual({ category_id: 3 })
  })

  it('clears the filters', async () => {
    const { router, user } = renderApp(
      '/transactions?uncategorized=true',
      handlers,
    )
    await user.click(
      await screen.findByRole('button', { name: 'Quitar filtros' }),
    )
    expect(router.state.location.search).toBe('')
    expect(
      screen.queryByRole('button', { name: 'Quitar filtros' }),
    ).not.toBeInTheDocument()
  })
})
