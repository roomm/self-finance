import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Schemas } from '@/api/client'
import { page } from '@/test/fixtures'
import { renderApp } from '@/test/render'

const item: Schemas['ReviewItemOut'] = {
  transaction_id: 10,
  booking_date: '2026-07-20',
  amount: '-12.50',
  currency: 'EUR',
  description: 'COMPRA CINES VALENCIA',
  counterparty: 'CINESA',
  category_id: 3,
  category_path: 'Ocio',
  confidence: '0.55',
}

const assignment = {
  transaction_id: 10,
  category_id: 3,
  category_path: 'Ocio',
  source: 'manual',
  confidence: null,
  confirmed: true,
}

const handlers = {
  'GET /api/review': page([item]),
  'POST /api/transactions/{transaction_id}/category/confirm': assignment,
  'PUT /api/transactions/{transaction_id}/category': {
    assignment,
    rule_id: 7,
    applied_count: 5,
  },
  'POST /api/rules/preview': { total: 6, applicable: 5, sample: [] },
}

describe('ReviewPage', () => {
  it('shows the AI suggestion and accepts it', async () => {
    const { api, user } = renderApp('/review', handlers)
    expect(await screen.findByText('COMPRA CINES VALENCIA')).toBeInTheDocument()
    expect(screen.getByText(/55\s% de confianza/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Aceptar' }))
    await waitFor(() =>
      expect(
        api.callsTo('POST /api/transactions/{transaction_id}/category/confirm'),
      ).toHaveLength(1),
    )
    expect(
      api.callsTo('POST /api/transactions/{transaction_id}/category/confirm')[0]
        .path,
    ).toBe('/api/transactions/10/category/confirm')
  })

  it('corrects the category', async () => {
    const { api, user } = renderApp('/review', handlers)
    await user.click(
      await screen.findByRole('combobox', {
        name: 'Corregir la categoría de COMPRA CINES VALENCIA',
      }),
    )
    await user.click(await screen.findByRole('option', { name: 'Hogar' }))
    await waitFor(() =>
      expect(
        api.callsTo('PUT /api/transactions/{transaction_id}/category'),
      ).toHaveLength(1),
    )
    expect(
      api.callsTo('PUT /api/transactions/{transaction_id}/category')[0].body,
    ).toEqual({ category_id: 1 })
  })

  it('creates a rule from the counterparty', async () => {
    const { api, user } = renderApp('/review', handlers)
    await user.click(await screen.findByRole('button', { name: 'Crear regla' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByLabelText('Texto')).toHaveValue('CINESA')
    expect(
      await within(dialog).findByText(
        (_, element) =>
          element?.textContent?.startsWith(
            'Coincide con 6 movimientos; se aplicará a 5',
          ) ?? false,
        { selector: 'p' },
      ),
    ).toBeInTheDocument()
    await user.click(
      within(dialog).getByRole('button', { name: 'Crear regla' }),
    )
    expect(
      await screen.findByText('Aplicada a 5 movimientos.'),
    ).toBeInTheDocument()
    expect(
      api.callsTo('PUT /api/transactions/{transaction_id}/category')[0].body,
    ).toEqual({
      category_id: 3,
      rule: {
        pattern: 'CINESA',
        field: 'counterparty',
        match_type: 'contains',
        priority: 100,
      },
    })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('says when there is nothing to review', async () => {
    renderApp('/review', { ...handlers, 'GET /api/review': page([]) })
    expect(
      await screen.findByText('No hay nada pendiente de revisar.'),
    ).toBeInTheDocument()
  })
})
