import { keepPreviousData } from '@tanstack/react-query'
import {
  DownloadIcon,
  ListFilterIcon,
  PencilIcon,
  SearchIcon,
  SparklesIcon,
  UserIcon,
  XIcon,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router'
import type { Schemas } from '@/api/client'
import { useApi } from '@/api/context'
import { Amount } from '@/components/Amount'
import { CategorySelect } from '@/components/CategorySelect'
import { PageHeader } from '@/components/PageHeader'
import { EmptyState, ErrorAlert, LoadingRows } from '@/components/QueryState'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '@/components/ui/tooltip'
import { useCategories } from '@/hooks/useCategories'
import { accountLabel, formatDate, formatPercent } from '@/lib/format'

const PAGE_SIZE = 50
const TEXT_DEBOUNCE_MS = 300
const ALL = 'all'
const UNCATEGORIZED = 'none'

// Filter names match the API query parameters
const FILTER_KEYS = [
  'text',
  'date_from',
  'date_to',
  'category_id',
  'uncategorized',
  'account_id',
  'min_amount',
  'max_amount',
] as const

type Transaction = Schemas['TransactionOut']

function useFilters() {
  const [searchParams, setSearchParams] = useSearchParams()
  const get = (key: string) => searchParams.get(key) ?? undefined
  const number = (key: string) => {
    const value = get(key)
    return value === undefined ? undefined : Number(value)
  }
  const filters = {
    text: get('text'),
    date_from: get('date_from'),
    date_to: get('date_to'),
    category_id: number('category_id'),
    uncategorized: get('uncategorized') === 'true' || undefined,
    account_id: number('account_id'),
    min_amount: get('min_amount'),
    max_amount: get('max_amount'),
  }
  const page = Math.max(number('page') ?? 0, 0)

  // Changing a filter goes back to the first page
  const update = (changes: Record<string, string | undefined>) =>
    setSearchParams(
      (params) => {
        for (const [key, value] of Object.entries(changes)) {
          if (value === undefined || value === '') {
            params.delete(key)
          } else {
            params.set(key, value)
          }
        }
        if (!('page' in changes)) {
          params.delete('page')
        }
        return params
      },
      { replace: true },
    )
  const exportUrl = () => {
    const params = new URLSearchParams()
    for (const key of FILTER_KEYS) {
      const value = searchParams.get(key)
      if (value) {
        params.set(key, value)
      }
    }
    return `/api/transactions/export?${params}`
  }
  const active = FILTER_KEYS.some((key) => searchParams.has(key))
  const clear = () => setSearchParams({}, { replace: true })
  return { filters, page, update, exportUrl, active, clear }
}

function SearchInput({
  value,
  onChange,
}: {
  value: string | undefined
  onChange: (text: string) => void
}) {
  const [text, setText] = useState(value ?? '')
  const [synced, setSynced] = useState(value)
  if (value !== synced) {
    setSynced(value)
    setText(value ?? '')
  }
  useEffect(() => {
    if (text === (value ?? '')) {
      return
    }
    const timer = setTimeout(() => onChange(text), TEXT_DEBOUNCE_MS)
    return () => clearTimeout(timer)
  }, [text, value, onChange])
  return (
    <div className="relative">
      <SearchIcon className="absolute top-2 left-2.5 size-4 text-muted-foreground" />
      <Input
        type="search"
        value={text}
        onChange={(event) => setText(event.target.value)}
        placeholder="Buscar en el concepto o el ordenante"
        aria-label="Buscar"
        className="pl-8"
      />
    </div>
  )
}

function Filters({
  filters: state,
}: {
  filters: ReturnType<typeof useFilters>
}) {
  const { $api } = useApi()
  const { categories } = useCategories()
  const bank = $api.useQuery('get', '/api/bank/status')
  const accounts = bank.data?.accounts ?? []
  const { filters, update } = state
  const categoryValue = filters.uncategorized
    ? UNCATEGORIZED
    : filters.category_id !== undefined
      ? String(filters.category_id)
      : ALL

  return (
    <div className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      <div className="sm:col-span-2">
        <SearchInput
          value={filters.text}
          onChange={(text) => update({ text })}
        />
      </div>
      <Select
        value={categoryValue}
        onValueChange={(value) =>
          update({
            category_id:
              value === ALL || value === UNCATEGORIZED ? undefined : value,
            uncategorized: value === UNCATEGORIZED ? 'true' : undefined,
          })
        }
      >
        <SelectTrigger aria-label="Categoría" className="w-full">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={ALL}>Todas las categorías</SelectItem>
          <SelectItem value={UNCATEGORIZED}>Sin categoría</SelectItem>
          {categories.map((category) => (
            <SelectItem key={category.id} value={String(category.id)}>
              {category.path}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {accounts.length > 1 ? (
        <Select
          value={
            filters.account_id !== undefined ? String(filters.account_id) : ALL
          }
          onValueChange={(value) =>
            update({ account_id: value === ALL ? undefined : value })
          }
        >
          <SelectTrigger aria-label="Cuenta" className="w-full">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>Todas las cuentas</SelectItem>
            {accounts.map((account) => (
              <SelectItem key={account.id} value={String(account.id)}>
                {accountLabel(account)}
                {account.ignored && ' (fuera del panel)'}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      ) : (
        <div className="hidden lg:block" />
      )}
      <div className="grid grid-cols-2 gap-2 sm:col-span-2">
        <div className="grid gap-1">
          <Label htmlFor="date_from" className="text-xs text-muted-foreground">
            Desde
          </Label>
          <Input
            id="date_from"
            type="date"
            value={filters.date_from ?? ''}
            onChange={(event) => update({ date_from: event.target.value })}
          />
        </div>
        <div className="grid gap-1">
          <Label htmlFor="date_to" className="text-xs text-muted-foreground">
            Hasta
          </Label>
          <Input
            id="date_to"
            type="date"
            value={filters.date_to ?? ''}
            onChange={(event) => update({ date_to: event.target.value })}
          />
        </div>
      </div>
      <div className="grid grid-cols-2 gap-2 sm:col-span-2">
        <div className="grid gap-1">
          <Label htmlFor="min_amount" className="text-xs text-muted-foreground">
            Importe mínimo
          </Label>
          <Input
            id="min_amount"
            type="number"
            step="0.01"
            placeholder="-100"
            value={filters.min_amount ?? ''}
            onChange={(event) => update({ min_amount: event.target.value })}
          />
        </div>
        <div className="grid gap-1">
          <Label htmlFor="max_amount" className="text-xs text-muted-foreground">
            Importe máximo
          </Label>
          <Input
            id="max_amount"
            type="number"
            step="0.01"
            placeholder="0"
            value={filters.max_amount ?? ''}
            onChange={(event) => update({ max_amount: event.target.value })}
          />
        </div>
      </div>
    </div>
  )
}

const SOURCE_ICONS = {
  rule: ListFilterIcon,
  ai: SparklesIcon,
  manual: UserIcon,
}

function sourceLabel(category: NonNullable<Transaction['category']>): string {
  switch (category.source) {
    case 'rule':
      return 'Asignada por una regla'
    case 'manual':
      return 'Asignada a mano'
    case 'ai': {
      const confidence =
        category.confidence !== null
          ? ` (${formatPercent(category.confidence)} de confianza)`
          : ''
      const state = category.confirmed ? 'confirmada' : 'sin confirmar'
      return `Sugerida por la IA${confidence}, ${state}`
    }
  }
}

function CategoryCell({ transaction }: { transaction: Transaction }) {
  const { $api } = useApi()
  const [editing, setEditing] = useState(false)
  const correct = $api.useMutation(
    'put',
    '/api/transactions/{transaction_id}/category',
  )
  const { category } = transaction

  if (editing) {
    return (
      <CategorySelect
        value={category?.id ?? null}
        defaultOpen
        aria-label="Nueva categoría"
        onOpenChange={(open) => !open && setEditing(false)}
        onChange={(categoryId) => {
          setEditing(false)
          if (categoryId !== null && categoryId !== category?.id) {
            correct.mutate({
              params: { path: { transaction_id: transaction.id } },
              body: { category_id: categoryId },
            })
          }
        }}
      />
    )
  }
  const Icon = category ? SOURCE_ICONS[category.source] : null
  return (
    <div className="flex items-center gap-1">
      {category && Icon ? (
        <Tooltip>
          <TooltipTrigger asChild>
            <Badge
              variant={
                category.source === 'ai' && !category.confirmed
                  ? 'outline'
                  : 'secondary'
              }
              className="max-w-56 truncate"
            >
              <Icon />
              {category.path}
            </Badge>
          </TooltipTrigger>
          <TooltipContent>{sourceLabel(category)}</TooltipContent>
        </Tooltip>
      ) : (
        <span className="text-xs text-muted-foreground">Sin categoría</span>
      )}
      <Button
        variant="ghost"
        size="icon-xs"
        aria-label={`Cambiar la categoría de ${transaction.description}`}
        disabled={correct.isPending}
        onClick={() => setEditing(true)}
      >
        <PencilIcon />
      </Button>
    </div>
  )
}

function TransactionsTable({ items }: { items: Transaction[] }) {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead className="w-28">Fecha</TableHead>
          <TableHead>Concepto</TableHead>
          <TableHead>Categoría</TableHead>
          <TableHead className="text-right">Importe</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {items.map((transaction) => (
          <TableRow key={transaction.id}>
            <TableCell className="text-muted-foreground">
              {formatDate(transaction.booking_date ?? transaction.value_date)}
            </TableCell>
            <TableCell className="max-w-md whitespace-normal">
              <div className="flex items-center gap-2">
                <span className="line-clamp-2">{transaction.description}</span>
                {transaction.status === 'PDNG' && (
                  <Badge variant="outline">Pendiente</Badge>
                )}
              </div>
              {transaction.counterparty && (
                <div className="text-xs text-muted-foreground">
                  {transaction.counterparty}
                </div>
              )}
            </TableCell>
            <TableCell>
              <CategoryCell transaction={transaction} />
            </TableCell>
            <TableCell className="text-right">
              <Amount
                value={transaction.amount}
                currency={transaction.currency}
              />
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

export function TransactionsPage() {
  const { $api } = useApi()
  const state = useFilters()
  const { filters, page, update } = state
  const query = $api.useQuery(
    'get',
    '/api/transactions',
    {
      params: {
        query: { ...filters, limit: PAGE_SIZE, offset: page * PAGE_SIZE },
      },
    },
    { placeholderData: keepPreviousData },
  )
  const total = query.data?.total ?? 0
  const first = page * PAGE_SIZE

  return (
    <>
      <PageHeader
        title="Movimientos"
        description="Busca, filtra y corrige la categoría de tus movimientos"
        actions={
          <>
            {state.active && (
              <Button variant="ghost" onClick={state.clear}>
                <XIcon />
                Quitar filtros
              </Button>
            )}
            <Button variant="outline" asChild>
              <a href={state.exportUrl()} download>
                <DownloadIcon />
                Exportar CSV
              </a>
            </Button>
          </>
        }
      />
      <Filters filters={state} />
      {query.isError ? (
        <ErrorAlert error={query.error} onRetry={() => query.refetch()} />
      ) : !query.data ? (
        <LoadingRows rows={8} />
      ) : query.data.items.length === 0 ? (
        <EmptyState>No hay movimientos con estos filtros.</EmptyState>
      ) : (
        <>
          <div className="rounded-lg border">
            <TransactionsTable items={query.data.items} />
          </div>
          <div className="mt-4 flex items-center justify-between text-sm text-muted-foreground">
            <span>
              {first + 1}–{first + query.data.items.length} de {total}
            </span>
            <div className="flex gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={page === 0}
                onClick={() => update({ page: String(page - 1) })}
              >
                Anterior
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={first + PAGE_SIZE >= total}
                onClick={() => update({ page: String(page + 1) })}
              >
                Siguiente
              </Button>
            </div>
          </div>
        </>
      )}
    </>
  )
}
