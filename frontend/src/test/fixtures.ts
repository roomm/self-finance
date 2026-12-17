import type { Schemas } from '@/api/client'

type Category = Schemas['CategoryOut']

export const categories: Category[] = [
  { id: 1, name: 'Hogar', path: 'Hogar', kind: 'expense', parent_id: null },
  {
    id: 2,
    name: 'Supermercado',
    path: 'Hogar > Supermercado',
    kind: 'expense',
    parent_id: 1,
  },
  { id: 3, name: 'Ocio', path: 'Ocio', kind: 'expense', parent_id: null },
  { id: 4, name: 'Nómina', path: 'Nómina', kind: 'income', parent_id: null },
  {
    id: 5,
    name: 'Traspasos',
    path: 'Traspasos',
    kind: 'transfer',
    parent_id: null,
  },
]

export function category(id: number): Category {
  const found = categories.find((item) => item.id === id)
  if (found === undefined) {
    throw new Error(`No category ${id}`)
  }
  return found
}

export function bankStatus(
  overrides: Partial<Schemas['BankStatus']> = {},
): Schemas['BankStatus'] {
  return {
    connected: true,
    aspsp_name: 'Banco Sabadell',
    status: 'active',
    valid_until: '2026-12-31T00:00:00Z',
    days_left: 120,
    expires_soon: false,
    reauthorization_required: false,
    accounts: [
      {
        id: 1,
        name: 'Cuenta Online',
        iban: 'ES7600810000000000000001',
        currency: 'EUR',
        ignored: false,
        transaction_count: 42,
        last_sync_at: '2026-08-01T08:00:00Z',
        last_sync_status: 'success',
        last_sync_error: null,
      },
    ],
    ...overrides,
  }
}

export function transaction(
  overrides: Partial<Schemas['TransactionOut']> = {},
): Schemas['TransactionOut'] {
  return {
    id: 1,
    account_id: 1,
    status: 'BOOK',
    booking_date: '2026-07-15',
    value_date: '2026-07-15',
    amount: '-45.20',
    currency: 'EUR',
    description: 'COMPRA MERCADONA VALENCIA',
    counterparty: 'MERCADONA',
    balance_after: '1000.00',
    category: {
      id: 2,
      path: 'Hogar > Supermercado',
      kind: 'expense',
      source: 'rule',
      confidence: null,
      confirmed: true,
    },
    ...overrides,
  }
}

export function page<T>(items: T[], total = items.length) {
  return { total, items }
}
