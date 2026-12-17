import { PencilIcon, PlusIcon } from 'lucide-react'
import { useMemo, useState } from 'react'
import { toast } from 'sonner'
import type { Schemas } from '@/api/client'
import { useApi } from '@/api/context'
import { CategorySelect } from '@/components/CategorySelect'
import { ConfirmDelete } from '@/components/ConfirmDelete'
import { PageHeader } from '@/components/PageHeader'
import { EmptyState, ErrorAlert, LoadingRows } from '@/components/QueryState'
import { RuleFields, RulePreview } from '@/components/rules/RuleFields'
import {
  EMPTY_RULE,
  MATCH_TYPE_LABELS,
  RULE_FIELD_LABELS,
  type RuleDraft,
} from '@/components/rules/ruleDraft'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import {
  CATEGORY_KIND_LABELS,
  useCategories,
  type Category,
  type CategoryKind,
} from '@/hooks/useCategories'

type Rule = Schemas['CategoryRuleOut']

function appliedToast(title: string, appliedCount: number) {
  toast.success(title, {
    description:
      appliedCount > 0
        ? `Aplicada a ${appliedCount} movimientos.`
        : 'No ha cambiado ningún movimiento.',
  })
}

function RuleDialog({
  rule,
  onClose,
}: {
  rule: Rule | null
  onClose: () => void
}) {
  const { $api } = useApi()
  const [draft, setDraft] = useState<RuleDraft>(() =>
    rule
      ? {
          category_id: rule.category_id,
          pattern: rule.pattern,
          field: rule.field,
          match_type: rule.match_type,
          priority: rule.priority,
          is_active: rule.is_active,
        }
      : EMPTY_RULE,
  )
  const options = {
    onSuccess: (saved: Schemas['SavedCategoryRuleOut']) => {
      appliedToast(
        rule ? 'Regla actualizada' : 'Regla creada',
        saved.applied_count,
      )
      onClose()
    },
  }
  const create = $api.useMutation('post', '/api/rules', options)
  const update = $api.useMutation('put', '/api/rules/{rule_id}', options)
  const pending = create.isPending || update.isPending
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
            const body = {
              ...draft,
              category_id: draft.category_id,
              pattern: draft.pattern.trim(),
            }
            if (rule) {
              update.mutate({ params: { path: { rule_id: rule.id } }, body })
            } else {
              create.mutate({ body })
            }
          }}
        >
          <DialogHeader>
            <DialogTitle>{rule ? 'Editar regla' : 'Nueva regla'}</DialogTitle>
            <DialogDescription>
              Al guardarla activa, se aplica a los movimientos sin categoría y a
              las sugerencias de la IA sin confirmar.
            </DialogDescription>
          </DialogHeader>
          <RuleFields draft={draft} onChange={setDraft} advanced />
          <RulePreview
            pattern={draft.pattern}
            field={draft.field}
            match_type={draft.match_type}
          />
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

function RuleRow({ rule, onEdit }: { rule: Rule; onEdit: () => void }) {
  const { $api } = useApi()
  const update = $api.useMutation('put', '/api/rules/{rule_id}', {
    onSuccess: (saved) =>
      saved.rule.is_active
        ? appliedToast('Regla activada', saved.applied_count)
        : toast.success('Regla desactivada'),
  })
  const remove = $api.useMutation('delete', '/api/rules/{rule_id}', {
    onSuccess: () => toast.success('Regla eliminada'),
  })
  const condition = `${RULE_FIELD_LABELS[rule.field]} ${MATCH_TYPE_LABELS[
    rule.match_type
  ].toLowerCase()}`
  return (
    <TableRow className={rule.is_active ? undefined : 'opacity-60'}>
      <TableCell className="tabular-nums">{rule.priority}</TableCell>
      <TableCell className="whitespace-normal">
        <span className="text-muted-foreground">{condition}</span>{' '}
        <code className="rounded bg-muted px-1 py-0.5 text-xs">
          {rule.pattern}
        </code>
      </TableCell>
      <TableCell>
        <Badge variant="secondary">{rule.category_path}</Badge>
      </TableCell>
      <TableCell>
        <Switch
          checked={rule.is_active}
          disabled={update.isPending}
          aria-label={`Regla «${rule.pattern}» activa`}
          onCheckedChange={(checked) =>
            update.mutate({
              params: { path: { rule_id: rule.id } },
              body: {
                category_id: rule.category_id,
                pattern: rule.pattern,
                field: rule.field,
                match_type: rule.match_type,
                priority: rule.priority,
                is_active: checked,
              },
            })
          }
        />
      </TableCell>
      <TableCell className="text-right">
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label={`Editar la regla «${rule.pattern}»`}
          onClick={onEdit}
        >
          <PencilIcon />
        </Button>
        <ConfirmDelete
          label={`Eliminar la regla «${rule.pattern}»`}
          title="¿Eliminar la regla?"
          description="Los movimientos ya categorizados por ella conservan su categoría."
          disabled={remove.isPending}
          onConfirm={() =>
            remove.mutate({ params: { path: { rule_id: rule.id } } })
          }
        />
      </TableCell>
    </TableRow>
  )
}

function RulesTab() {
  const { $api } = useApi()
  const query = $api.useQuery('get', '/api/rules')
  const [editing, setEditing] = useState<Rule | 'new' | null>(null)
  return (
    <>
      <div className="mb-4 flex justify-end">
        <Button onClick={() => setEditing('new')}>
          <PlusIcon />
          Nueva regla
        </Button>
      </div>
      {query.isError ? (
        <ErrorAlert error={query.error} onRetry={() => query.refetch()} />
      ) : !query.data ? (
        <LoadingRows rows={6} />
      ) : query.data.length === 0 ? (
        <EmptyState>Aún no hay reglas.</EmptyState>
      ) : (
        <div className="rounded-lg border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-20">Prioridad</TableHead>
                <TableHead>Condición</TableHead>
                <TableHead>Categoría</TableHead>
                <TableHead className="w-20">Activa</TableHead>
                <TableHead className="w-24" />
              </TableRow>
            </TableHeader>
            <TableBody>
              {query.data.map((rule) => (
                <RuleRow
                  key={rule.id}
                  rule={rule}
                  onEdit={() => setEditing(rule)}
                />
              ))}
            </TableBody>
          </Table>
        </div>
      )}
      {editing !== null && (
        <RuleDialog
          rule={editing === 'new' ? null : editing}
          onClose={() => setEditing(null)}
        />
      )}
    </>
  )
}

const CATEGORY_KINDS = Object.keys(CATEGORY_KIND_LABELS) as CategoryKind[]
const NO_PARENT = 'Ninguna (categoría principal)'

function CategoryDialog({
  category,
  parentId,
  onClose,
}: {
  // Edits this category, else creates one under `parentId`
  category: Category | null
  parentId: number | null
  onClose: () => void
}) {
  const { $api } = useApi()
  const [name, setName] = useState(category?.name ?? '')
  const [parent, setParent] = useState(category ? category.parent_id : parentId)
  const [kind, setKind] = useState<CategoryKind>(category?.kind ?? 'expense')
  const options = {
    onSuccess: () => {
      toast.success(category ? 'Categoría actualizada' : 'Categoría creada')
      onClose()
    },
  }
  const create = $api.useMutation('post', '/api/categories', options)
  const update = $api.useMutation(
    'put',
    '/api/categories/{category_id}',
    options,
  )
  const pending = create.isPending || update.isPending

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <form
          className="grid gap-4"
          onSubmit={(event) => {
            event.preventDefault()
            // Subcategories take the kind of their parent
            const body = {
              name: name.trim(),
              parent_id: parent,
              kind: parent === null ? kind : null,
            }
            if (category) {
              update.mutate({
                params: { path: { category_id: category.id } },
                body,
              })
            } else {
              create.mutate({ body })
            }
          }}
        >
          <DialogHeader>
            <DialogTitle>
              {category ? 'Editar categoría' : 'Nueva categoría'}
            </DialogTitle>
            <DialogDescription>
              Las subcategorías heredan el tipo de su categoría principal.
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-2">
            <Label htmlFor="category-name">Nombre</Label>
            <Input
              id="category-name"
              required
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          </div>
          <div className="grid gap-2">
            <Label htmlFor="category-parent">Dentro de</Label>
            <CategorySelect
              id="category-parent"
              value={parent}
              onChange={setParent}
              noneLabel={NO_PARENT}
            />
          </div>
          {parent === null && (
            <div className="grid gap-2">
              <Label htmlFor="category-kind">Tipo</Label>
              <Select
                value={kind}
                onValueChange={(value) => setKind(value as CategoryKind)}
              >
                <SelectTrigger id="category-kind" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {CATEGORY_KINDS.map((value) => (
                    <SelectItem key={value} value={value}>
                      {CATEGORY_KIND_LABELS[value]}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancelar
            </Button>
            <Button type="submit" disabled={name.trim() === '' || pending}>
              Guardar
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function DeleteCategory({ category }: { category: Category }) {
  const { $api } = useApi()
  const [reassignTo, setReassignTo] = useState<number | null>(null)
  const remove = $api.useMutation('delete', '/api/categories/{category_id}', {
    onSuccess: (result) =>
      toast.success('Categoría eliminada', {
        description:
          result.moved_transactions > 0 || result.moved_rules > 0
            ? `Movidos ${result.moved_transactions} movimientos y ${result.moved_rules} reglas.`
            : undefined,
      }),
  })
  return (
    <ConfirmDelete
      label={`Eliminar ${category.path}`}
      title={`¿Eliminar «${category.path}»?`}
      description="Se eliminan también sus presupuestos. Si tiene movimientos, elige a qué categoría moverlos junto con sus reglas; si no, sus reglas se eliminan."
      disabled={remove.isPending}
      onConfirm={() =>
        remove.mutate({
          params: {
            path: { category_id: category.id },
            query: reassignTo === null ? {} : { reassign_to: reassignTo },
          },
        })
      }
    >
      <div className="grid gap-2">
        <Label htmlFor={`reassign-${category.id}`}>
          Mover sus movimientos a
        </Label>
        <CategorySelect
          id={`reassign-${category.id}`}
          value={reassignTo}
          onChange={setReassignTo}
          noneLabel="No mover (no tiene movimientos)"
        />
      </div>
    </ConfirmDelete>
  )
}

function CategoriesTab() {
  const { categories, isError, error, refetch, data } = useCategories()
  const [editing, setEditing] = useState<{
    category: Category | null
    parentId: number | null
  } | null>(null)
  const hasChildren = useMemo(
    () =>
      new Set(categories.map((c) => c.parent_id).filter((id) => id !== null)),
    [categories],
  )
  return (
    <>
      <div className="mb-4 flex justify-end">
        <Button onClick={() => setEditing({ category: null, parentId: null })}>
          <PlusIcon />
          Nueva categoría
        </Button>
      </div>
      {isError ? (
        <ErrorAlert error={error} onRetry={() => refetch()} />
      ) : !data ? (
        <LoadingRows rows={6} />
      ) : (
        <div className="rounded-lg border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Categoría</TableHead>
                <TableHead className="w-28">Tipo</TableHead>
                <TableHead className="w-32" />
              </TableRow>
            </TableHeader>
            <TableBody>
              {categories.map((category) => (
                <TableRow key={category.id}>
                  <TableCell
                    className={
                      category.parent_id === null ? 'font-medium' : 'pl-8'
                    }
                  >
                    {category.name}
                  </TableCell>
                  <TableCell>
                    <Badge variant="outline">
                      {CATEGORY_KIND_LABELS[category.kind]}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-right">
                    {category.parent_id === null && (
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        aria-label={`Añadir una subcategoría a ${category.name}`}
                        onClick={() =>
                          setEditing({ category: null, parentId: category.id })
                        }
                      >
                        <PlusIcon />
                      </Button>
                    )}
                    <Button
                      variant="ghost"
                      size="icon-sm"
                      aria-label={`Editar ${category.path}`}
                      onClick={() =>
                        setEditing({ category, parentId: category.parent_id })
                      }
                    >
                      <PencilIcon />
                    </Button>
                    {!hasChildren.has(category.id) && (
                      <DeleteCategory category={category} />
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
      {editing !== null && (
        <CategoryDialog
          category={editing.category}
          parentId={editing.parentId}
          onClose={() => setEditing(null)}
        />
      )}
    </>
  )
}

export function RulesPage() {
  return (
    <>
      <PageHeader
        title="Reglas y categorías"
        description="Las reglas categorizan los movimientos automáticamente antes de recurrir a la IA"
      />
      <Tabs defaultValue="rules">
        <TabsList>
          <TabsTrigger value="rules">Reglas</TabsTrigger>
          <TabsTrigger value="categories">Categorías</TabsTrigger>
        </TabsList>
        <TabsContent value="rules" className="mt-4">
          <RulesTab />
        </TabsContent>
        <TabsContent value="categories" className="mt-4">
          <CategoriesTab />
        </TabsContent>
      </Tabs>
    </>
  )
}
