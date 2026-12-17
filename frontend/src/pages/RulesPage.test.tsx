import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Schemas } from '@/api/client'
import { renderApp } from '@/test/render'

const rule: Schemas['CategoryRuleOut'] = {
  id: 4,
  category_id: 2,
  category_path: 'Hogar > Supermercado',
  pattern: 'MERCADONA',
  field: 'counterparty',
  match_type: 'contains',
  priority: 10,
  is_active: true,
}

const handlers = {
  'GET /api/rules': [rule],
  'POST /api/rules': ({ body }: { body: unknown }) => ({
    rule: { ...rule, ...(body as object), id: 5, category_path: 'Ocio' },
    applied_count: 2,
  }),
  'PUT /api/rules/{rule_id}': ({ body }: { body: unknown }) => ({
    rule: { ...rule, ...(body as object) },
    applied_count: 0,
  }),
  'POST /api/rules/preview': { total: 3, applicable: 2, sample: [] },
  'POST /api/categories': {
    id: 9,
    name: 'Luz',
    path: 'Hogar > Luz',
    kind: 'expense',
    parent_id: 1,
  },
  'DELETE /api/categories/{category_id}': {
    moved_transactions: 4,
    moved_rules: 1,
  },
}

describe('RulesPage', () => {
  it('lists the rules and deactivates one', async () => {
    const { api, user } = renderApp('/rules', handlers)
    expect(
      await screen.findByText('Ordenante / beneficiario contiene'),
    ).toBeInTheDocument()
    await user.click(
      screen.getByRole('switch', { name: 'Regla «MERCADONA» activa' }),
    )
    expect(await screen.findByText('Regla desactivada')).toBeInTheDocument()
    expect(api.callsTo('PUT /api/rules/{rule_id}')[0].body).toEqual({
      category_id: 2,
      pattern: 'MERCADONA',
      field: 'counterparty',
      match_type: 'contains',
      priority: 10,
      is_active: false,
    })
  })

  it('creates a rule after previewing its matches', async () => {
    const { api, user } = renderApp('/rules', handlers)
    await user.click(await screen.findByRole('button', { name: 'Nueva regla' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(
      within(dialog).getByRole('combobox', { name: 'Categoría' }),
    )
    await user.click(await screen.findByRole('option', { name: 'Ocio' }))
    await user.type(within(dialog).getByLabelText('Texto'), ' netflix ')
    expect(
      await within(dialog).findByText(
        (_, element) =>
          element?.textContent?.startsWith('Coincide con 3 movimientos') ??
          false,
        { selector: 'p' },
      ),
    ).toBeInTheDocument()
    expect(api.callsTo('POST /api/rules/preview').at(-1)?.body).toEqual({
      pattern: 'netflix',
      field: 'description',
      match_type: 'contains',
    })
    await user.click(within(dialog).getByRole('button', { name: 'Guardar' }))
    expect(await screen.findByText('Regla creada')).toBeInTheDocument()
    expect(api.callsTo('POST /api/rules')[0].body).toEqual({
      category_id: 3,
      pattern: 'netflix',
      field: 'description',
      match_type: 'contains',
      priority: 100,
      is_active: true,
    })
  })

  it('adds a subcategory', async () => {
    const { api, user } = renderApp('/rules', handlers)
    await user.click(await screen.findByRole('tab', { name: 'Categorías' }))
    await user.click(
      await screen.findByRole('button', {
        name: 'Añadir una subcategoría a Hogar',
      }),
    )
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).queryByText('Tipo')).not.toBeInTheDocument()
    await user.type(within(dialog).getByLabelText('Nombre'), 'Luz')
    await user.click(within(dialog).getByRole('button', { name: 'Guardar' }))
    expect(await screen.findByText('Categoría creada')).toBeInTheDocument()
    expect(api.callsTo('POST /api/categories')[0].body).toEqual({
      name: 'Luz',
      parent_id: 1,
      kind: null,
    })
  })

  it('moves the transactions of a deleted category', async () => {
    const { api, user } = renderApp('/rules', handlers)
    await user.click(await screen.findByRole('tab', { name: 'Categorías' }))
    expect(
      await screen.findByRole('button', { name: 'Editar Hogar' }),
    ).toBeInTheDocument()
    // Categories with subcategories can't be deleted
    expect(
      screen.queryByRole('button', { name: 'Eliminar Hogar' }),
    ).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Eliminar Ocio' }))
    const dialog = await screen.findByRole('alertdialog')
    await user.click(
      within(dialog).getByRole('combobox', { name: 'Mover sus movimientos a' }),
    )
    await user.click(await screen.findByRole('option', { name: 'Hogar' }))
    await user.click(within(dialog).getByRole('button', { name: 'Eliminar' }))
    expect(
      await screen.findByText('Movidos 4 movimientos y 1 reglas.'),
    ).toBeInTheDocument()
    const [call] = api.callsTo('DELETE /api/categories/{category_id}')
    expect(call.path).toBe('/api/categories/3')
    expect(call.query.get('reassign_to')).toBe('1')
  })
})
