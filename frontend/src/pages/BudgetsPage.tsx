import { PencilIcon, PlusIcon } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import type { Schemas } from '@/api/client'
import { useApi } from '@/api/context'
import { CategorySelect } from '@/components/CategorySelect'
import { ConfirmDelete } from '@/components/ConfirmDelete'
import { MonthPicker } from '@/components/MonthPicker'
import { PageHeader } from '@/components/PageHeader'
import { EmptyState, ErrorAlert, LoadingRows } from '@/components/QueryState'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Progress } from '@/components/ui/progress'
import {
  currentMonth,
  formatMoney,
  formatMonth,
  formatPercent,
  type Month,
} from '@/lib/format'
import { cn } from '@/lib/utils'

type BudgetStatus = Schemas['BudgetStatusOut']
type Budget = Schemas['BudgetOut']

const EXPENSE_KINDS = ['expense'] as const

const STATUS_STYLES: Record<
  Schemas['BudgetStatus'],
  { label: string; bar: string; text: string }
> = {
  ok: { label: 'En orden', bar: 'bg-income', text: 'text-income' },
  warning: {
    label: 'Cerca del límite',
    bar: 'bg-warning',
    text: 'text-warning',
  },
  exceeded: { label: 'Superado', bar: 'bg-expense', text: 'text-expense' },
}

function BudgetDialog({
  budget,
  month,
  onClose,
}: {
  // Edits this budget, else creates one
  budget: Budget | null
  month: Month
  onClose: () => void
}) {
  const { $api } = useApi()
  const [categoryId, setCategoryId] = useState(budget?.category_id ?? null)
  const [startMonth, setStartMonth] = useState(budget?.start_month ?? month)
  const [limit, setLimit] = useState(budget?.limit_amount ?? '')
  const options = {
    onSuccess: () => {
      toast.success(budget ? 'Presupuesto actualizado' : 'Presupuesto creado')
      onClose()
    },
  }
  const create = $api.useMutation('post', '/api/budgets', options)
  const update = $api.useMutation('put', '/api/budgets/{budget_id}', options)
  const pending = create.isPending || update.isPending
  const valid = categoryId !== null && startMonth !== '' && Number(limit) > 0

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <form
          className="grid gap-4"
          onSubmit={(event) => {
            event.preventDefault()
            if (categoryId === null) {
              return
            }
            const body = {
              category_id: categoryId,
              start_month: startMonth,
              limit_amount: limit,
            }
            if (budget) {
              update.mutate({
                params: { path: { budget_id: budget.id } },
                body,
              })
            } else {
              create.mutate({ body })
            }
          }}
        >
          <DialogHeader>
            <DialogTitle>
              {budget ? 'Editar presupuesto' : 'Nuevo presupuesto'}
            </DialogTitle>
            <DialogDescription>
              Se repite cada mes a partir del mes de inicio, hasta que crees
              otro para la misma categoría. Incluye sus subcategorías.
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-2">
            <Label htmlFor="budget-category">Categoría</Label>
            <CategorySelect
              id="budget-category"
              value={categoryId}
              onChange={setCategoryId}
              kinds={EXPENSE_KINDS}
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="grid gap-2">
              <Label htmlFor="budget-start">Desde</Label>
              <Input
                id="budget-start"
                type="month"
                required
                value={startMonth}
                onChange={(event) => setStartMonth(event.target.value)}
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="budget-limit">Límite mensual (€)</Label>
              <Input
                id="budget-limit"
                type="number"
                inputMode="decimal"
                min="0.01"
                step="0.01"
                required
                value={limit}
                onChange={(event) => setLimit(event.target.value)}
              />
            </div>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancelar
            </Button>
            <Button type="submit" disabled={!valid || pending}>
              Guardar
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function BudgetRow({
  item,
  onEdit,
}: {
  item: BudgetStatus
  onEdit: () => void
}) {
  const { $api } = useApi()
  const remove = $api.useMutation('delete', '/api/budgets/{budget_id}', {
    onSuccess: () => toast.success('Presupuesto eliminado'),
  })
  const { budget, progress } = item
  const style = STATUS_STYLES[progress.status]
  const remaining = Number(progress.remaining)
  return (
    <Card size="sm">
      <CardContent className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <span className="font-medium">{budget.category_path}</span>
            {progress.status !== 'ok' && (
              <Badge variant="outline" className={style.text}>
                {style.label}
              </Badge>
            )}
          </div>
          <div className="flex items-center gap-1">
            <span className="mr-2 text-xs text-muted-foreground">
              desde {formatMonth(budget.start_month)}
            </span>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={`Editar el presupuesto de ${budget.category_path}`}
              onClick={onEdit}
            >
              <PencilIcon />
            </Button>
            <ConfirmDelete
              label={`Eliminar el presupuesto de ${budget.category_path}`}
              title="¿Eliminar el presupuesto?"
              description={`Se eliminará el presupuesto de ${budget.category_path} desde ${formatMonth(budget.start_month)}.`}
              disabled={remove.isPending}
              onConfirm={() =>
                remove.mutate({ params: { path: { budget_id: budget.id } } })
              }
            />
          </div>
        </div>
        <Progress
          value={Math.min(Number(progress.ratio), 1) * 100}
          className="h-2"
          indicatorClassName={style.bar}
          aria-label={`${formatPercent(progress.ratio)} gastado`}
        />
        <div className="flex justify-between text-sm">
          <span className="tabular-nums">
            {formatMoney(progress.spent)} de {formatMoney(progress.limit)}
            <span className="ml-2 text-muted-foreground">
              ({formatPercent(progress.ratio)})
            </span>
          </span>
          <span className={cn('tabular-nums', remaining < 0 && style.text)}>
            {remaining < 0
              ? `${formatMoney(-remaining)} por encima`
              : `Quedan ${formatMoney(remaining)}`}
          </span>
        </div>
      </CardContent>
    </Card>
  )
}

export function BudgetsPage() {
  const { $api } = useApi()
  const [month, setMonth] = useState<Month>(currentMonth)
  const [editing, setEditing] = useState<Budget | 'new' | null>(null)
  const query = $api.useQuery('get', '/api/budgets/status', {
    params: { query: { month } },
  })
  const items = query.data?.items ?? []
  const limit = items.reduce((sum, i) => sum + Number(i.progress.limit), 0)
  const spent = items.reduce((sum, i) => sum + Number(i.progress.spent), 0)
  return (
    <>
      <PageHeader
        title="Presupuestos"
        description="Límites de gasto mensuales por categoría"
        actions={
          <>
            <MonthPicker value={month} onChange={setMonth} />
            <Button onClick={() => setEditing('new')}>
              <PlusIcon />
              Nuevo presupuesto
            </Button>
          </>
        }
      />
      {query.isError ? (
        <ErrorAlert error={query.error} onRetry={() => query.refetch()} />
      ) : !query.data ? (
        <LoadingRows rows={4} />
      ) : items.length === 0 ? (
        <EmptyState>No hay presupuestos para este mes.</EmptyState>
      ) : (
        <>
          <p className="mb-3 text-sm text-muted-foreground">
            Total: {formatMoney(spent)} de {formatMoney(limit)}
          </p>
          <div className="space-y-3">
            {items.map((item) => (
              <BudgetRow
                key={item.budget.id}
                item={item}
                onEdit={() => setEditing(item.budget)}
              />
            ))}
          </div>
        </>
      )}
      {editing !== null && (
        <BudgetDialog
          budget={editing === 'new' ? null : editing}
          month={month}
          onClose={() => setEditing(null)}
        />
      )}
    </>
  )
}
