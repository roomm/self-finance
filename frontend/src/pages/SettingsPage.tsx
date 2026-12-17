import { useQueryClient } from '@tanstack/react-query'
import { LandmarkIcon, RefreshCwIcon } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import type { Schemas } from '@/api/client'
import { useApi } from '@/api/context'
import { PageHeader } from '@/components/PageHeader'
import { ErrorAlert, LoadingRows } from '@/components/QueryState'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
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
import { accountLabel, formatDateTime } from '@/lib/format'
import { redirectTo } from '@/lib/navigation'

const DEFAULT_BANK = 'Banco Sabadell'
const SYNC_POLL_MS = 2000
// Tolerates clock differences between the browser and the backend
const SYNC_CLOCK_SLACK_MS = 5000

type SyncStatus = Schemas['SyncStatus']

const SYNC_STATUS: Record<SyncStatus, { label: string; className: string }> = {
  running: { label: 'En curso', className: '' },
  success: { label: 'Correcta', className: 'text-income' },
  failed: { label: 'Fallida', className: 'text-expense' },
}

function SyncBadge({ status }: { status: SyncStatus | null }) {
  if (status === null) {
    return <span className="text-muted-foreground">Nunca</span>
  }
  const { label, className } = SYNC_STATUS[status]
  return (
    <Badge variant="outline" className={className}>
      {label}
    </Badge>
  )
}

function consentText(status: Schemas['BankStatus']): string {
  if (!status.connected) {
    return 'No hay ningún banco conectado.'
  }
  if (status.reauthorization_required) {
    return `El acceso a ${status.aspsp_name} ha caducado: vuelve a autorizarlo.`
  }
  return `Conectado a ${status.aspsp_name} hasta el ${formatDateTime(status.valid_until)} (${status.days_left} días).`
}

type SyncRun = Schemas['SyncRunOut']

function isWaiting(runs: SyncRun[] | undefined, requestedAt: number | null) {
  if (requestedAt === null) {
    return false
  }
  const latest = runs?.[0]
  return (
    latest === undefined ||
    latest.status === 'running' ||
    new Date(latest.started_at).getTime() < requestedAt - SYNC_CLOCK_SLACK_MS
  )
}

function useSyncRuns() {
  const { $api } = useApi()
  const queryClient = useQueryClient()
  // Set when "sync now" is accepted, until its run finishes
  const [requestedAt, setRequestedAt] = useState<number | null>(null)
  const runs = $api.useQuery(
    'get',
    '/api/sync/runs',
    { params: { query: { limit: 5 } } },
    {
      refetchInterval: (query) =>
        isWaiting(query.state.data, requestedAt) ||
        query.state.data?.some((run) => run.status === 'running')
          ? SYNC_POLL_MS
          : false,
    },
  )
  const waiting = isWaiting(runs.data, requestedAt)
  const finished = requestedAt !== null && !waiting ? runs.data?.[0] : undefined
  const notified = useRef<number | null>(null)
  useEffect(() => {
    if (finished === undefined || notified.current === finished.id) {
      return
    }
    notified.current = finished.id
    void queryClient.invalidateQueries()
    if (finished.status === 'success') {
      toast.success('Sincronización completada', {
        description: `${finished.inserted_count} movimientos nuevos.`,
      })
    } else {
      toast.error('La sincronización ha fallado', {
        description: finished.error ?? undefined,
      })
    }
  }, [finished, queryClient])

  const sync = $api.useMutation('post', '/api/sync', {
    onSuccess: () => {
      setRequestedAt(Date.now())
      toast.info('Sincronizando…')
    },
  })
  const running =
    waiting || runs.data?.some((run) => run.status === 'running') === true
  return { runs, sync, running }
}

type AccountStatus = Schemas['AccountStatus']

function AccountRow({ account }: { account: AccountStatus }) {
  const { $api } = useApi()
  const update = $api.useMutation('put', '/api/bank/accounts/{account_id}', {
    onSuccess: (saved) =>
      toast.success(
        saved.ignored
          ? 'Cuenta ignorada en el panel y los presupuestos'
          : 'Cuenta incluida en el panel y los presupuestos',
      ),
  })
  return (
    <TableRow className={account.ignored ? 'opacity-60' : undefined}>
      <TableCell>
        <div>{account.name ?? `Cuenta ${account.id}`}</div>
        <div className="text-xs text-muted-foreground">{account.iban}</div>
      </TableCell>
      <TableCell className="text-right tabular-nums">
        {account.transaction_count}
      </TableCell>
      <TableCell>{formatDateTime(account.last_sync_at)}</TableCell>
      <TableCell className="whitespace-normal">
        <SyncBadge status={account.last_sync_status} />
        {account.last_sync_error && (
          <p className="mt-1 text-xs text-expense">{account.last_sync_error}</p>
        )}
      </TableCell>
      <TableCell>
        <Switch
          checked={!account.ignored}
          disabled={update.isPending}
          aria-label={`Incluir ${accountLabel(account)} en el panel`}
          onCheckedChange={(checked) =>
            update.mutate({
              params: { path: { account_id: account.id } },
              body: { ignored: !checked },
            })
          }
        />
      </TableCell>
    </TableRow>
  )
}

function BankCard() {
  const { $api } = useApi()
  const status = $api.useQuery('get', '/api/bank/status')
  const { runs, sync, running } = useSyncRuns()
  const authorize = $api.useMutation('post', '/api/bank/auth', {
    onSuccess: ({ url }) => redirectTo(url),
  })
  const data = status.data
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <LandmarkIcon className="size-5" />
          Banco
        </CardTitle>
        <CardDescription>
          {data ? consentText(data) : 'Comprobando la conexión…'}
        </CardDescription>
        <CardAction className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            disabled={!data || authorize.isPending}
            onClick={() =>
              authorize.mutate({
                body: {
                  aspsp_name: data?.aspsp_name ?? DEFAULT_BANK,
                  aspsp_country: 'ES',
                },
              })
            }
          >
            {data?.connected ? 'Volver a autorizar' : 'Conectar banco'}
          </Button>
          <Button
            disabled={!data?.connected || running || sync.isPending}
            onClick={() => sync.mutate({})}
          >
            <RefreshCwIcon className={running ? 'animate-spin' : undefined} />
            Sincronizar ahora
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent className="space-y-6">
        {status.isError ? (
          <ErrorAlert error={status.error} onRetry={() => status.refetch()} />
        ) : !data ? (
          <LoadingRows rows={2} />
        ) : (
          data.accounts.length > 0 && (
            <div>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Cuenta</TableHead>
                    <TableHead className="text-right">Movimientos</TableHead>
                    <TableHead>Última sincronización</TableHead>
                    <TableHead>Estado</TableHead>
                    <TableHead>En el panel</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data.accounts.map((account) => (
                    <AccountRow key={account.id} account={account} />
                  ))}
                </TableBody>
              </Table>
              <p className="mt-2 text-xs text-muted-foreground">
                Las cuentas fuera del panel se siguen sincronizando y aparecen
                en Movimientos, pero no cuentan en el panel ni en los
                presupuestos.
              </p>
            </div>
          )
        )}
        {runs.data && runs.data.length > 0 && (
          <div>
            <h3 className="mb-2 text-sm font-medium">
              Últimas sincronizaciones
            </h3>
            <ul className="space-y-1 text-sm">
              {runs.data.map((run) => (
                <li key={run.id} className="flex flex-wrap items-center gap-2">
                  <span className="text-muted-foreground">
                    {formatDateTime(run.started_at)}
                  </span>
                  <SyncBadge status={run.status} />
                  {run.status !== 'running' && (
                    <span>
                      {run.inserted_count} nuevos de {run.fetched_count}
                    </span>
                  )}
                  {run.error && (
                    <span className="text-xs text-expense">{run.error}</span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}
      </CardContent>
    </Card>
  )
}

type AIProvider = Schemas['AIProvider']

const PROVIDER_LABELS: Record<AIProvider, string> = {
  none: 'Sin IA (solo reglas)',
  openrouter: 'OpenRouter (en la nube)',
  llamacpp: 'llama.cpp (local)',
}
const FROM_ENV = 'env'

function AIForm({ settings }: { settings: Schemas['AISettingsOut'] }) {
  const { $api } = useApi()
  const { overrides, effective } = settings
  const [provider, setProvider] = useState<AIProvider | null>(
    overrides.llm_provider ?? null,
  )
  const [openrouterModel, setOpenrouterModel] = useState(
    overrides.openrouter_model ?? '',
  )
  const [llamacppModel, setLlamacppModel] = useState(
    overrides.llamacpp_model ?? '',
  )
  const [threshold, setThreshold] = useState(
    overrides.confidence_threshold ?? '',
  )
  const save = $api.useMutation('put', '/api/settings/ai', {
    onSuccess: () => toast.success('Ajustes de IA guardados'),
  })
  const reset = () => {
    setProvider(null)
    setOpenrouterModel('')
    setLlamacppModel('')
    setThreshold('')
  }
  // Empty fields keep the value from the environment (.env)
  const body = {
    llm_provider: provider,
    openrouter_model: openrouterModel.trim() || null,
    llamacpp_model: llamacppModel.trim() || null,
    confidence_threshold: threshold === '' ? null : threshold,
  }
  const thresholdValue = Number(threshold)
  const valid = threshold === '' || (thresholdValue >= 0 && thresholdValue <= 1)

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        save.mutate({ body })
      }}
    >
      <CardContent className="grid gap-4 sm:grid-cols-2">
        <div className="grid gap-2">
          <Label htmlFor="ai-provider">Proveedor</Label>
          <Select
            value={provider ?? FROM_ENV}
            onValueChange={(value) =>
              setProvider(value === FROM_ENV ? null : (value as AIProvider))
            }
          >
            <SelectTrigger id="ai-provider" className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={FROM_ENV}>Por defecto (.env)</SelectItem>
              {Object.entries(PROVIDER_LABELS).map(([value, label]) => (
                <SelectItem key={value} value={value}>
                  {label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <p className="text-xs text-muted-foreground">
            En uso: {PROVIDER_LABELS[effective.llm_provider]}
          </p>
        </div>
        <div className="grid gap-2">
          <Label htmlFor="ai-threshold">Umbral de confianza</Label>
          <Input
            id="ai-threshold"
            type="number"
            min="0"
            max="1"
            step="0.05"
            placeholder={effective.confidence_threshold}
            value={threshold}
            onChange={(event) => setThreshold(event.target.value)}
          />
          <p className="text-xs text-muted-foreground">
            Entre 0 y 1. Las sugerencias por debajo van a Revisión.
          </p>
        </div>
        <div className="grid gap-2">
          <Label htmlFor="ai-openrouter">Modelo de OpenRouter</Label>
          <Input
            id="ai-openrouter"
            placeholder={effective.openrouter_model}
            value={openrouterModel}
            onChange={(event) => setOpenrouterModel(event.target.value)}
          />
        </div>
        <div className="grid gap-2">
          <Label htmlFor="ai-llamacpp">Modelo de llama.cpp</Label>
          <Input
            id="ai-llamacpp"
            placeholder={effective.llamacpp_model}
            value={llamacppModel}
            onChange={(event) => setLlamacppModel(event.target.value)}
          />
        </div>
      </CardContent>
      <CardFooter className="mt-4 justify-end gap-2">
        <Button type="button" variant="outline" onClick={reset}>
          Usar los valores del .env
        </Button>
        <Button type="submit" disabled={!valid || save.isPending}>
          Guardar
        </Button>
      </CardFooter>
    </form>
  )
}

function AICard() {
  const { $api } = useApi()
  const query = $api.useQuery('get', '/api/settings/ai')
  return (
    <Card>
      <CardHeader>
        <CardTitle>Categorización con IA</CardTitle>
        <CardDescription>
          Los campos vacíos usan el valor del archivo .env.
        </CardDescription>
        {query.data && (
          <CardAction>
            <Badge
              variant="outline"
              className={query.data.ai_enabled ? 'text-income' : undefined}
            >
              {query.data.ai_enabled ? 'IA activa' : 'IA desactivada'}
            </Badge>
          </CardAction>
        )}
      </CardHeader>
      {query.isError ? (
        <CardContent>
          <ErrorAlert error={query.error} onRetry={() => query.refetch()} />
        </CardContent>
      ) : !query.data ? (
        <CardContent>
          <LoadingRows rows={2} />
        </CardContent>
      ) : (
        <AIForm settings={query.data} />
      )}
    </Card>
  )
}

export function SettingsPage() {
  return (
    <>
      <PageHeader title="Ajustes" description="Conexión con el banco e IA" />
      <div className="space-y-6">
        <BankCard />
        <AICard />
      </div>
    </>
  )
}
