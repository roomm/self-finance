import { HandCoinsIcon, PencilIcon, PlusIcon } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import type { Schemas } from '@/api/client'
import { useApi } from '@/api/context'
import { ConfirmDelete } from '@/components/ConfirmDelete'
import { PageHeader } from '@/components/PageHeader'
import { EmptyState, ErrorAlert, LoadingRows } from '@/components/QueryState'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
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
import { formatDate, formatMoney, formatPercent } from '@/lib/format'

type Goal = Schemas['GoalOut']

const STATUS_STYLES: Record<
  Schemas['GoalStatus'],
  { label: string; bar: string; badge: string }
> = {
  in_progress: { label: 'En curso', bar: 'bg-primary', badge: '' },
  achieved: { label: 'Conseguido', bar: 'bg-income', badge: 'text-income' },
  overdue: {
    label: 'Fuera de plazo',
    bar: 'bg-expense',
    badge: 'text-expense',
  },
}

function GoalDialog({
  goal,
  onClose,
}: {
  goal: Goal | null
  onClose: () => void
}) {
  const { $api } = useApi()
  const [name, setName] = useState(goal?.name ?? '')
  const [target, setTarget] = useState(goal?.target_amount ?? '')
  const [targetDate, setTargetDate] = useState(goal?.target_date ?? '')
  const [current, setCurrent] = useState(goal?.current_amount ?? '0')
  const options = {
    onSuccess: () => {
      toast.success(goal ? 'Objetivo actualizado' : 'Objetivo creado')
      onClose()
    },
  }
  const create = $api.useMutation('post', '/api/goals', options)
  const update = $api.useMutation('put', '/api/goals/{goal_id}', options)
  const pending = create.isPending || update.isPending
  const valid = name.trim() !== '' && Number(target) > 0 && Number(current) >= 0

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <form
          className="grid gap-4"
          onSubmit={(event) => {
            event.preventDefault()
            const body = {
              name: name.trim(),
              target_amount: target,
              target_date: targetDate || null,
              current_amount: current || '0',
            }
            if (goal) {
              update.mutate({ params: { path: { goal_id: goal.id } }, body })
            } else {
              create.mutate({ body })
            }
          }}
        >
          <DialogHeader>
            <DialogTitle>
              {goal ? 'Editar objetivo' : 'Nuevo objetivo'}
            </DialogTitle>
            <DialogDescription>
              Con una fecha objetivo, calcula cuánto ahorrar cada mes.
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-2">
            <Label htmlFor="goal-name">Nombre</Label>
            <Input
              id="goal-name"
              required
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="Fondo de emergencia"
            />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="grid gap-2">
              <Label htmlFor="goal-target">Importe objetivo (€)</Label>
              <Input
                id="goal-target"
                type="number"
                inputMode="decimal"
                min="0.01"
                step="0.01"
                required
                value={target}
                onChange={(event) => setTarget(event.target.value)}
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="goal-date">Fecha objetivo (opcional)</Label>
              <Input
                id="goal-date"
                type="date"
                value={targetDate}
                onChange={(event) => setTargetDate(event.target.value)}
              />
            </div>
          </div>
          <div className="grid gap-2">
            <Label htmlFor="goal-current">Ahorrado hasta ahora (€)</Label>
            <Input
              id="goal-current"
              type="number"
              inputMode="decimal"
              min="0"
              step="0.01"
              value={current}
              onChange={(event) => setCurrent(event.target.value)}
            />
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

function ContributionDialog({
  goal,
  onClose,
}: {
  goal: Goal
  onClose: () => void
}) {
  const { $api } = useApi()
  const [amount, setAmount] = useState('')
  const contribute = $api.useMutation(
    'post',
    '/api/goals/{goal_id}/contributions',
    {
      onSuccess: () => {
        toast.success(
          Number(amount) > 0 ? 'Aportación guardada' : 'Retirada guardada',
        )
        onClose()
      },
    },
  )
  const value = Number(amount)
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <form
          className="grid gap-4"
          onSubmit={(event) => {
            event.preventDefault()
            contribute.mutate({
              params: { path: { goal_id: goal.id } },
              body: { amount },
            })
          }}
        >
          <DialogHeader>
            <DialogTitle>Aportar a «{goal.name}»</DialogTitle>
            <DialogDescription>
              Llevas {formatMoney(goal.current_amount)} de{' '}
              {formatMoney(goal.target_amount)}. Usa un importe negativo para
              retirar.
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-2">
            <Label htmlFor="contribution-amount">Importe (€)</Label>
            <Input
              id="contribution-amount"
              type="number"
              inputMode="decimal"
              step="0.01"
              required
              autoFocus
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
            />
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancelar
            </Button>
            <Button
              type="submit"
              disabled={amount === '' || value === 0 || contribute.isPending}
            >
              Guardar
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function plan(goal: Goal): string {
  const { progress } = goal
  switch (progress.status) {
    case 'achieved':
      return '¡Objetivo conseguido!'
    case 'overdue':
      return `La fecha ha pasado y faltan ${formatMoney(progress.remaining)}.`
    case 'in_progress':
      if (progress.monthly_contribution === null) {
        return `Faltan ${formatMoney(progress.remaining)}.`
      }
      return `Aporta ${formatMoney(progress.monthly_contribution)} al mes durante ${progress.months_left} ${progress.months_left === 1 ? 'mes' : 'meses'}.`
  }
}

function GoalCard({
  goal,
  onEdit,
  onContribute,
}: {
  goal: Goal
  onEdit: () => void
  onContribute: () => void
}) {
  const { $api } = useApi()
  const remove = $api.useMutation('delete', '/api/goals/{goal_id}', {
    onSuccess: () => toast.success('Objetivo eliminado'),
  })
  const style = STATUS_STYLES[goal.progress.status]
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          {goal.name}
          <Badge variant="outline" className={style.badge}>
            {style.label}
          </Badge>
        </CardTitle>
        <CardDescription>
          {goal.target_date
            ? `Para el ${formatDate(goal.target_date)}`
            : 'Sin fecha objetivo'}
        </CardDescription>
        <CardAction className="flex gap-1">
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label={`Editar ${goal.name}`}
            onClick={onEdit}
          >
            <PencilIcon />
          </Button>
          <ConfirmDelete
            label={`Eliminar ${goal.name}`}
            title="¿Eliminar el objetivo?"
            description={`Se eliminará «${goal.name}» y lo ahorrado registrado.`}
            disabled={remove.isPending}
            onConfirm={() =>
              remove.mutate({ params: { path: { goal_id: goal.id } } })
            }
          />
        </CardAction>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex items-baseline justify-between text-sm">
          <span className="text-lg font-semibold tabular-nums">
            {formatMoney(goal.current_amount)}
          </span>
          <span className="text-muted-foreground tabular-nums">
            de {formatMoney(goal.target_amount)} ·{' '}
            {formatPercent(goal.progress.ratio)}
          </span>
        </div>
        <Progress
          value={Math.min(Number(goal.progress.ratio), 1) * 100}
          className="h-2"
          indicatorClassName={style.bar}
          aria-label={`${formatPercent(goal.progress.ratio)} conseguido`}
        />
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-sm text-muted-foreground">{plan(goal)}</p>
          <Button size="sm" variant="outline" onClick={onContribute}>
            <HandCoinsIcon />
            Aportar
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}

export function GoalsPage() {
  const { $api } = useApi()
  const query = $api.useQuery('get', '/api/goals')
  const [editing, setEditing] = useState<Goal | 'new' | null>(null)
  const [contributing, setContributing] = useState<Goal | null>(null)
  return (
    <>
      <PageHeader
        title="Objetivos"
        description="Metas de ahorro y lo que necesitas aportar cada mes"
        actions={
          <Button onClick={() => setEditing('new')}>
            <PlusIcon />
            Nuevo objetivo
          </Button>
        }
      />
      {query.isError ? (
        <ErrorAlert error={query.error} onRetry={() => query.refetch()} />
      ) : !query.data ? (
        <LoadingRows rows={3} />
      ) : query.data.length === 0 ? (
        <EmptyState>Aún no tienes objetivos de ahorro.</EmptyState>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {query.data.map((goal) => (
            <GoalCard
              key={goal.id}
              goal={goal}
              onEdit={() => setEditing(goal)}
              onContribute={() => setContributing(goal)}
            />
          ))}
        </div>
      )}
      {editing !== null && (
        <GoalDialog
          goal={editing === 'new' ? null : editing}
          onClose={() => setEditing(null)}
        />
      )}
      {contributing && (
        <ContributionDialog
          goal={contributing}
          onClose={() => setContributing(null)}
        />
      )}
    </>
  )
}
