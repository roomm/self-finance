import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Schemas } from '@/api/client'
import { currentMonth } from '@/lib/format'
import { renderApp } from '@/test/render'

const month = currentMonth()

function status(
  id: number,
  path: string,
  progress: Schemas['BudgetProgressOut'],
): Schemas['BudgetStatusOut'] {
  return {
    budget: {
      id,
      category_id: id,
      category_path: path,
      start_month: '2026-01',
      limit_amount: progress.limit,
    },
    progress,
  }
}

const handlers = {
  'GET /api/budgets/status': {
    month,
    items: [
      status(1, 'Hogar', {
        limit: '100',
        spent: '120',
        remaining: '-20',
        ratio: '1.2',
        status: 'exceeded',
      }),
      status(3, 'Ocio', {
        limit: '200',
        spent: '50',
        remaining: '150',
        ratio: '0.25',
        status: 'ok',
      }),
    ],
  },
  'POST /api/budgets': {
    id: 9,
    category_id: 3,
    category_path: 'Ocio',
    start_month: month,
    limit_amount: '80',
  },
}

describe('BudgetsPage', () => {
  it('shows how each budget is going', async () => {
    renderApp('/budgets', handlers)
    expect(await screen.findByText('Superado')).toBeInTheDocument()
    expect(screen.getByText(/20,00\s€ por encima/)).toBeInTheDocument()
    expect(screen.getByText(/Quedan 150,00\s€/)).toBeInTheDocument()
    expect(
      screen.getByText(/Total: 170,00\s€ de 300,00\s€/),
    ).toBeInTheDocument()
    expect(screen.getByLabelText(/120\s% gastado/)).toBeInTheDocument()
  })

  it('creates a budget for an expense category', async () => {
    const { api, user } = renderApp('/budgets', handlers)
    await user.click(
      await screen.findByRole('button', { name: 'Nuevo presupuesto' }),
    )
    const dialog = await screen.findByRole('dialog')
    await user.click(
      within(dialog).getByRole('combobox', { name: 'Categoría' }),
    )
    expect(
      screen.queryByRole('option', { name: 'Nómina' }),
    ).not.toBeInTheDocument()
    await user.click(screen.getByRole('option', { name: 'Ocio' }))
    await user.type(within(dialog).getByLabelText('Límite mensual (€)'), '80')
    await user.click(within(dialog).getByRole('button', { name: 'Guardar' }))
    await waitFor(() =>
      expect(api.callsTo('POST /api/budgets')).toHaveLength(1),
    )
    expect(api.callsTo('POST /api/budgets')[0].body).toEqual({
      category_id: 3,
      start_month: month,
      limit_amount: '80',
    })
    expect(await screen.findByText('Presupuesto creado')).toBeInTheDocument()
  })
})
