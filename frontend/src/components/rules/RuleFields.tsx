import { useApi } from '@/api/context'
import { Amount } from '@/components/Amount'
import { CategorySelect } from '@/components/CategorySelect'
import { ErrorAlert } from '@/components/QueryState'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { Switch } from '@/components/ui/switch'
import { useDebouncedValue } from '@/hooks/useDebouncedValue'
import { formatDate } from '@/lib/format'
import {
  MATCH_TYPE_LABELS,
  RULE_FIELD_LABELS,
  type RuleDraft,
  type RuleField,
  type RuleMatchType,
} from './ruleDraft'

const PREVIEW_DEBOUNCE_MS = 400

export function RuleFields({
  draft,
  onChange,
  advanced = false,
}: {
  draft: RuleDraft
  onChange: (draft: RuleDraft) => void
  // Priority and active flag, for the rules editor
  advanced?: boolean
}) {
  const set = <K extends keyof RuleDraft>(key: K, value: RuleDraft[K]) =>
    onChange({ ...draft, [key]: value })
  return (
    <div className="grid gap-4">
      <div className="grid gap-2">
        <Label htmlFor="rule-category">Categoría</Label>
        <CategorySelect
          id="rule-category"
          value={draft.category_id}
          onChange={(categoryId) => set('category_id', categoryId)}
        />
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="grid gap-2">
          <Label htmlFor="rule-field">Campo</Label>
          <Select
            value={draft.field}
            onValueChange={(value) => set('field', value as RuleField)}
          >
            <SelectTrigger id="rule-field" className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {Object.entries(RULE_FIELD_LABELS).map(([value, label]) => (
                <SelectItem key={value} value={value}>
                  {label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="grid gap-2">
          <Label htmlFor="rule-match-type">Coincidencia</Label>
          <Select
            value={draft.match_type}
            onValueChange={(value) => set('match_type', value as RuleMatchType)}
          >
            <SelectTrigger id="rule-match-type" className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {Object.entries(MATCH_TYPE_LABELS).map(([value, label]) => (
                <SelectItem key={value} value={value}>
                  {label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>
      <div className="grid gap-2">
        <Label htmlFor="rule-pattern">Texto</Label>
        <Input
          id="rule-pattern"
          value={draft.pattern}
          onChange={(event) => set('pattern', event.target.value)}
          placeholder="MERCADONA"
          autoComplete="off"
        />
        <p className="text-xs text-muted-foreground">
          Sin distinguir mayúsculas ni acentos.
        </p>
      </div>
      {advanced && (
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="grid gap-2">
            <Label htmlFor="rule-priority">Prioridad</Label>
            <Input
              id="rule-priority"
              type="number"
              min={0}
              value={draft.priority}
              onChange={(event) => set('priority', Number(event.target.value))}
            />
            <p className="text-xs text-muted-foreground">
              Si varias reglas coinciden, gana la de número más bajo.
            </p>
          </div>
          <div className="flex items-center gap-2 sm:mt-7">
            <Switch
              id="rule-active"
              checked={draft.is_active}
              onCheckedChange={(checked) => set('is_active', checked)}
            />
            <Label htmlFor="rule-active">Activa</Label>
          </div>
        </div>
      )}
    </div>
  )
}

export function RulePreview({
  pattern,
  field,
  match_type,
}: Pick<RuleDraft, 'pattern' | 'field' | 'match_type'>) {
  const { $api } = useApi()
  const debounced = useDebouncedValue(pattern.trim(), PREVIEW_DEBOUNCE_MS)
  const body = { pattern: debounced, field, match_type }
  const preview = $api.useQuery(
    'post',
    '/api/rules/preview',
    { body },
    { enabled: body.pattern !== '', retry: false },
  )
  if (body.pattern === '') {
    return null
  }
  if (preview.isError) {
    return <ErrorAlert title="Patrón no válido" error={preview.error} />
  }
  if (!preview.data) {
    return <Skeleton className="h-16 w-full" />
  }
  const { total, applicable, sample } = preview.data
  return (
    <div
      className="rounded-lg border bg-muted/40 p-3 text-sm"
      aria-live="polite"
    >
      <p>
        Coincide con <strong>{total}</strong> movimientos; se aplicará a{' '}
        <strong>{applicable}</strong> (sin categoría o con una sugerencia de la
        IA sin confirmar).
      </p>
      {sample.length > 0 && (
        <ul className="mt-2 space-y-1">
          {sample.map((transaction) => (
            <li key={transaction.id} className="flex justify-between gap-3">
              <span className="truncate">
                <span className="mr-2 text-muted-foreground">
                  {formatDate(
                    transaction.booking_date ?? transaction.value_date,
                  )}
                </span>
                {transaction.description}
              </span>
              <Amount
                value={transaction.amount}
                currency={transaction.currency}
              />
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
