import {
  ArrowLeftRightIcon,
  InboxIcon,
  LandmarkIcon,
  LayoutDashboardIcon,
  ListFilterIcon,
  PiggyBankIcon,
  SettingsIcon,
  TargetIcon,
  type LucideIcon,
} from 'lucide-react'
import { useEffect } from 'react'
import { Link, NavLink, Outlet, useSearchParams } from 'react-router'
import { toast } from 'sonner'
import { useApi } from '@/api/context'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'

interface NavItem {
  to: string
  label: string
  icon: LucideIcon
}

const NAV_ITEMS: NavItem[] = [
  { to: '/', label: 'Panel', icon: LayoutDashboardIcon },
  { to: '/transactions', label: 'Movimientos', icon: ArrowLeftRightIcon },
  { to: '/review', label: 'Revisión', icon: InboxIcon },
  { to: '/budgets', label: 'Presupuestos', icon: PiggyBankIcon },
  { to: '/goals', label: 'Objetivos', icon: TargetIcon },
  { to: '/rules', label: 'Reglas', icon: ListFilterIcon },
  { to: '/settings', label: 'Ajustes', icon: SettingsIcon },
]

function ReviewCount() {
  const { $api } = useApi()
  const { data } = $api.useQuery('get', '/api/review', {
    params: { query: { limit: 1 } },
  })
  if (!data?.total) {
    return null
  }
  return (
    <Badge variant="secondary" className="ml-auto" aria-label="pendientes">
      {data.total}
    </Badge>
  )
}

function Navigation() {
  return (
    <nav aria-label="Principal" className="flex gap-1 md:flex-col">
      {NAV_ITEMS.map(({ to, label, icon: Icon }) => (
        <NavLink
          key={to}
          to={to}
          end={to === '/'}
          className={({ isActive }) =>
            cn(
              'flex items-center gap-2 rounded-lg px-3 py-2 text-sm whitespace-nowrap transition-colors hover:bg-muted',
              isActive && 'bg-muted font-medium text-foreground',
              !isActive && 'text-muted-foreground',
            )
          }
        >
          <Icon className="size-4" />
          {label}
          {to === '/review' && <ReviewCount />}
        </NavLink>
      ))}
    </nav>
  )
}

const BANK_ERRORS: Record<string, string> = {
  access_denied: 'Has cancelado la autorización en el banco.',
  missing_code: 'El banco no devolvió la autorización.',
  bank_error: 'El banco no respondió correctamente.',
}

// The bank callback redirects to /?bank=connected or /?bank=error&reason=...
function useBankCallbackToast() {
  const [searchParams, setSearchParams] = useSearchParams()
  const bank = searchParams.get('bank')
  const reason = searchParams.get('reason')
  useEffect(() => {
    if (bank === null) {
      return
    }
    if (bank === 'connected') {
      toast.success('Banco conectado', {
        id: 'bank-callback',
        description: 'Sincronizando los movimientos…',
      })
    } else {
      toast.error('No se pudo conectar el banco', {
        id: 'bank-callback',
        description: (reason && BANK_ERRORS[reason]) ?? reason ?? undefined,
      })
    }
    setSearchParams(
      (params) => {
        params.delete('bank')
        params.delete('reason')
        return params
      },
      { replace: true },
    )
  }, [bank, reason, setSearchParams])
}

function ConsentBanner() {
  const { $api } = useApi()
  const { data } = $api.useQuery('get', '/api/bank/status')
  if (!data) {
    return null
  }
  let title: string | null = null
  if (!data.connected) {
    title = 'No hay ningún banco conectado'
  } else if (data.reauthorization_required) {
    title = 'El acceso al banco ha caducado'
  } else if (data.expires_soon) {
    title = `El acceso al banco caduca en ${data.days_left} días`
  }
  if (title === null) {
    return null
  }
  return (
    <Alert className="mb-6">
      <LandmarkIcon />
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>
        <p>
          Renueva la autorización en{' '}
          <Link to="/settings" className="underline underline-offset-4">
            Ajustes
          </Link>{' '}
          para seguir recibiendo movimientos.
        </p>
      </AlertDescription>
    </Alert>
  )
}

export function AppLayout() {
  useBankCallbackToast()
  return (
    <div className="flex min-h-svh flex-col md:flex-row">
      <aside className="border-b bg-sidebar p-3 md:sticky md:top-0 md:h-svh md:w-56 md:shrink-0 md:border-r md:border-b-0">
        <div className="mb-3 flex items-center gap-2 px-3 py-1 font-heading font-semibold">
          <PiggyBankIcon className="size-5" />
          Mis finanzas
        </div>
        <div className="overflow-x-auto">
          <Navigation />
        </div>
      </aside>
      <main className="min-w-0 flex-1 p-4 md:p-8">
        <div className="mx-auto max-w-6xl">
          <ConsentBanner />
          <Outlet />
        </div>
      </main>
    </div>
  )
}
