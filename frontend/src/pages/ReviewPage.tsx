import { keepPreviousData } from '@tanstack/react-query'
import { CheckIcon, ListFilterIcon } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import type { Schemas } from '@/api/client'
import { useApi } from '@/api/context'
import { Amount } from '@/components/Amount'
import { CategorySelect } from '@/components/CategorySelect'
import { PageHeader } from '@/components/PageHeader'
import { EmptyState, ErrorAlert, LoadingRows } from '@/components/QueryState'
import { RuleFields, RulePreview } from '@/components/rules/RuleFields'
import { EMPTY_RULE, type RuleDraft } from '@/components/rules/ruleDraft'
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
import { formatDate, formatPercent } from '@/lib/format'

const PAGE_SIZE = 25

type ReviewItem = Schemas['ReviewItemOut']

function draftFor(item: ReviewItem): RuleDraft {
  return item.counterparty
    ? {
        ...EMPTY_RULE,
        category_id: item.category_id,
        field: 'counterparty',
        pattern: item.counterparty,
      }
    : {
        ...EMPTY_RULE,
        category_id: item.category_id,
        pattern: item.description,
      }
}

function CreateRuleDialog({
  item,
  onClose,
}: {
  item: ReviewItem
  onClose: () => void
}) {
  const { $api } = useApi()
  const [draft, setDraft] = useState(() => draftFor(item))
  const correct = $api.useMutation(
    'put',
    '/api/transactions/{transaction_id}/category',
    {
      onSuccess: (result) => {
        toast.success('Regla creada', {
          description: `Aplicada a ${result.applied_count} movimientos.`,
        })
        onClose()
      },
    },
  )
  const valid = draft.category_id !== null && draft.pattern.trim() !== ''
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-xl">
        <form
          className="grid gap-4"
          onSubmit={(event) => {
            event.preventDefault()
            if (draft.category_id === null) {
              return
            }
            correct.mutate({
              params: { path: { transaction_id: item.transaction_id } },
              body: {
                category_id: draft.category_id,
                rule: {
                  pattern: draft.pattern.trim(),
                  field: draft.field,
                  match_type: draft.match_type,
                  priority: draft.priority,
                },
              },
            })
          }}
        >
          <DialogHeader>
            <DialogTitle>Crear una regla</DialogTitle>
            <DialogDescription>
              Asigna la categoría a este movimiento y a los que coincidan con la
              regla.
            </DialogDescription>
          </DialogHeader>
          <RuleFields draft={draft} onChange={setDraft} />
          <RulePreview
            pattern={draft.pattern}
            field={draft.field}
            match_type={draft.match_type}
          />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancelar
            </Button>
            <Button type="submit" disabled={!valid || correct.isPending}>
              Crear regla
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function ReviewCard({
  item,
  onCreateRule,
}: {
  item: ReviewItem
  onCreateRule: () => void
}) {
  const { $api } = useApi()
  const confirm = $api.useMutation(
    'post',
    '/api/transactions/{transaction_id}/category/confirm',
  )
  const correct = $api.useMutation(
    'put',
    '/api/transactions/{transaction_id}/category',
  )
  const path = { transaction_id: item.transaction_id }
  const busy = confirm.isPending || correct.isPending
  return (
    <Card size="sm">
      <CardContent className="grid gap-3 md:grid-cols-[1fr_auto] md:items-center">
        <div className="min-w-0">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <p className="font-medium">{item.description}</p>
            <Amount value={item.amount} currency={item.currency} />
          </div>
          <p className="text-sm text-muted-foreground">
            {formatDate(item.booking_date)}
            {item.counterparty && ` · ${item.counterparty}`}
          </p>
          <p className="mt-2 flex flex-wrap items-center gap-2 text-sm">
            Sugerencia:
            <Badge variant="secondary">{item.category_path}</Badge>
            {item.confidence !== null && (
              <span className="text-muted-foreground">
                {formatPercent(item.confidence)} de confianza
              </span>
            )}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            disabled={busy}
            onClick={() => confirm.mutate({ params: { path } })}
          >
            <CheckIcon />
            Aceptar
          </Button>
          <CategorySelect
            value={null}
            placeholder="Corregir…"
            aria-label={`Corregir la categoría de ${item.description}`}
            className="w-48 min-w-0"
            disabled={busy}
            onChange={(categoryId) =>
              categoryId !== null &&
              correct.mutate({
                params: { path },
                body: { category_id: categoryId },
              })
            }
          />
          <Button
            size="sm"
            variant="outline"
            disabled={busy}
            onClick={onCreateRule}
          >
            <ListFilterIcon />
            Crear regla
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}

export function ReviewPage() {
  const { $api } = useApi()
  const [page, setPage] = useState(0)
  const [ruleFor, setRuleFor] = useState<ReviewItem | null>(null)
  const query = $api.useQuery(
    'get',
    '/api/review',
    { params: { query: { limit: PAGE_SIZE, offset: page * PAGE_SIZE } } },
    { placeholderData: keepPreviousData },
  )
  const total = query.data?.total ?? 0
  // Back to the last page when the items on this one are all resolved
  const lastPage = Math.max(Math.ceil(total / PAGE_SIZE) - 1, 0)
  const outOfRange = query.data !== undefined && page > lastPage
  if (outOfRange) {
    setPage(lastPage)
  }
  return (
    <>
      <PageHeader
        title="Revisión"
        description="Sugerencias de la IA con poca confianza: acéptalas, corrígelas o crea una regla"
      />
      {query.isError ? (
        <ErrorAlert error={query.error} onRetry={() => query.refetch()} />
      ) : !query.data ? (
        <LoadingRows rows={5} />
      ) : query.data.items.length === 0 ? (
        <EmptyState>No hay nada pendiente de revisar.</EmptyState>
      ) : (
        <>
          <p className="mb-3 text-sm text-muted-foreground">
            {total} pendientes
          </p>
          <div className="space-y-3">
            {query.data.items.map((item) => (
              <ReviewCard
                key={item.transaction_id}
                item={item}
                onCreateRule={() => setRuleFor(item)}
              />
            ))}
          </div>
          {total > PAGE_SIZE && (
            <div className="mt-4 flex justify-end gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={page === 0}
                onClick={() => setPage(page - 1)}
              >
                Anterior
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={(page + 1) * PAGE_SIZE >= total}
                onClick={() => setPage(page + 1)}
              >
                Siguiente
              </Button>
            </div>
          )}
        </>
      )}
      {ruleFor && (
        <CreateRuleDialog item={ruleFor} onClose={() => setRuleFor(null)} />
      )}
    </>
  )
}
