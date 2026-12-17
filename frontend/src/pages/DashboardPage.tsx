import { useMemo, useState } from 'react'
import { Link } from 'react-router'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  XAxis,
  YAxis,
} from 'recharts'
import type { Schemas } from '@/api/client'
import { useApi } from '@/api/context'
import { MonthPicker } from '@/components/MonthPicker'
import { PageHeader } from '@/components/PageHeader'
import { EmptyState, ErrorAlert, LoadingRows } from '@/components/QueryState'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import {
  ChartContainer,
  ChartLegend,
  ChartLegendContent,
  ChartTooltip,
  ChartTooltipContent,
  type ChartConfig,
} from '@/components/ui/chart'
import {
  accountLabel,
  addMonths,
  currentMonth,
  formatDateTime,
  formatMoney,
  formatMonth,
  formatPercent,
  type Month,
} from '@/lib/format'
import { cn } from '@/lib/utils'

const TREND_CATEGORIES = 5
const UNCATEGORIZED = 'Sin categoría'

const compactMoney = new Intl.NumberFormat('es-ES', {
  notation: 'compact',
  maximumFractionDigits: 1,
})

function Kpi({
  title,
  value,
  detail,
  className,
}: {
  title: string
  value: string
  detail?: string
  className?: string
}) {
  return (
    <Card size="sm">
      <CardHeader>
        <CardDescription>{title}</CardDescription>
        <CardTitle className={cn('text-2xl tabular-nums', className)}>
          {value}
        </CardTitle>
        {detail && <p className="text-xs text-muted-foreground">{detail}</p>}
      </CardHeader>
    </Card>
  )
}

function changeFrom(current: number, previous: number | undefined) {
  if (previous === undefined || previous === 0) {
    return undefined
  }
  const change = (current - previous) / Math.abs(previous)
  const sign = change > 0 ? '+' : ''
  return `${sign}${formatPercent(change)} vs. mes anterior`
}

function Kpis({
  months,
  budgets,
  balance,
}: {
  months: Schemas['MonthSummaryOut'][]
  budgets: Schemas['BudgetStatusOut'][] | undefined
  balance: string
}) {
  const current = months.at(-1)
  const previous = months.at(-2)
  if (!current) {
    return null
  }
  const income = Number(current.income)
  const expenses = Number(current.expenses)
  const net = Number(current.net)
  const exceeded = budgets?.filter((b) => b.progress.status === 'exceeded')
  const warning = budgets?.filter((b) => b.progress.status === 'warning')
  let budgetsValue = '—'
  let budgetsDetail: string | undefined = 'Sin presupuestos este mes'
  if (budgets && budgets.length > 0) {
    budgetsValue = `${budgets.length - (exceeded?.length ?? 0)}/${budgets.length}`
    budgetsDetail = `${exceeded?.length ?? 0} superados · ${warning?.length ?? 0} en aviso`
  }
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
      <Kpi title="Saldo total" value={balance} detail="Al final del mes" />
      <Kpi
        title="Ingresos"
        value={formatMoney(income)}
        detail={changeFrom(income, previous && Number(previous.income))}
      />
      <Kpi
        title="Gastos"
        value={formatMoney(expenses)}
        detail={changeFrom(expenses, previous && Number(previous.expenses))}
      />
      <Kpi
        title="Ahorro"
        value={formatMoney(net)}
        className={net < 0 ? 'text-expense' : 'text-income'}
        detail={
          income > 0
            ? `${formatPercent(net / income)} de los ingresos`
            : undefined
        }
      />
      <Kpi
        title="Presupuestos en orden"
        value={budgetsValue}
        detail={budgetsDetail}
        className={exceeded?.length ? 'text-expense' : undefined}
      />
    </div>
  )
}

function Insights({ month }: { month: Month }) {
  const { $api } = useApi()
  const saved = $api.useQuery('get', '/api/dashboard/insights', {
    params: { query: { month } },
  })
  const insights = $api.useMutation('post', '/api/dashboard/insights')
  const result = insights.data ?? saved.data

  return (
    <Card>
      <CardHeader>
        <CardTitle>Resumen y recomendaciones de IA</CardTitle>
        <CardDescription>
          Al generar el resumen se envían al proveedor de IA configurado los
          ingresos, gastos, neto, saldo total y hasta diez categorías de gasto
          con sus nombres e importes. No se envían descripciones, contrapartes
          ni movimientos individuales. Según Ajustes, el proveedor puede ser
          externo; los nombres de categorías podrían contener datos personales.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {saved.isError && !result ? (
          <ErrorAlert error={saved.error} onRetry={() => saved.refetch()} />
        ) : saved.isPending ? (
          <LoadingRows rows={1} />
        ) : (
          <Button
            onClick={() => insights.mutate({ params: { query: { month } } })}
            disabled={insights.isPending}
          >
            {insights.isPending
              ? 'Generando…'
              : result
                ? 'Reemplazar resumen'
                : 'Generar resumen'}
          </Button>
        )}
        {insights.isError && (
          <ErrorAlert
            title="No se pudo generar el resumen"
            error={insights.error}
          />
        )}
        {result && (
          <div className="space-y-3 text-sm">
            <p className="text-muted-foreground">
              Generado el {formatDateTime(result.generated_at)}
            </p>
            <p className="text-muted-foreground">
              El resumen guardado no se actualiza automáticamente cuando cambian
              los datos.
            </p>
            <p className="whitespace-pre-wrap">{result.summary}</p>
            <h3 className="font-medium">Recomendaciones</h3>
            <ul className="list-disc space-y-1 pl-5">
              {result.recommendations.map((recommendation, index) => (
                <li key={index}>{recommendation}</li>
              ))}
            </ul>
            <p className="text-muted-foreground">
              Contenido generado por IA: comprueba las recomendaciones antes de
              tomar decisiones.
            </p>
          </div>
        )}
      </CardContent>
    </Card>
  )
}

const flowConfig = {
  income: { label: 'Ingresos', color: 'var(--income)' },
  expenses: { label: 'Gastos', color: 'var(--expense)' },
} satisfies ChartConfig

function IncomeVsExpenses({
  months,
}: {
  months: Schemas['MonthSummaryOut'][]
}) {
  const data = months.map((m) => ({
    month: formatMonth(m.month, 'short'),
    income: Number(m.income),
    expenses: Number(m.expenses),
  }))
  return (
    <ChartContainer config={flowConfig} className="h-72 w-full">
      <BarChart data={data} accessibilityLayer>
        <CartesianGrid vertical={false} />
        <XAxis dataKey="month" tickLine={false} axisLine={false} />
        <YAxis
          tickLine={false}
          axisLine={false}
          width={48}
          tickFormatter={(value: number) => compactMoney.format(value)}
        />
        <ChartTooltip
          content={
            <ChartTooltipContent
              formatter={(value, name) => (
                <div className="flex w-full justify-between gap-4">
                  <span className="text-muted-foreground">
                    {flowConfig[name as keyof typeof flowConfig]?.label}
                  </span>
                  <span className="font-mono tabular-nums">
                    {formatMoney(Number(value))}
                  </span>
                </div>
              )}
            />
          }
        />
        <ChartLegend content={<ChartLegendContent />} />
        <Bar dataKey="income" fill="var(--color-income)" radius={4} />
        <Bar dataKey="expenses" fill="var(--color-expenses)" radius={4} />
      </BarChart>
    </ChartContainer>
  )
}

const TOTAL = 'total'

function Balances({
  months,
  accounts,
}: {
  months: Schemas['MonthBalanceOut'][]
  accounts: Schemas['AccountStatus'][]
}) {
  const { data, config } = useMemo(() => {
    const names = new Map(accounts.map((a) => [a.id, accountLabel(a)]))
    const ids = months[0]?.accounts.map((a) => a.account_id) ?? []
    const config: ChartConfig = {
      [TOTAL]: { label: 'Total', color: 'var(--foreground)' },
      ...Object.fromEntries(
        ids.map((id, index) => [
          `a${id}`,
          {
            label: names.get(id) ?? `Cuenta ${id}`,
            color: `var(--chart-${(index % 5) + 1})`,
          },
        ]),
      ),
    }
    const data = months.map((m) => ({
      month: formatMonth(m.month, 'short'),
      [TOTAL]: Number(m.total),
      ...Object.fromEntries(
        m.accounts.map((a) => [
          `a${a.account_id}`,
          a.balance === null ? null : Number(a.balance),
        ]),
      ),
    }))
    return { data, config }
  }, [months, accounts])
  if (months.length === 0 || months[0].accounts.length === 0) {
    return <EmptyState>No hay movimientos para calcular el saldo.</EmptyState>
  }
  return (
    <ChartContainer config={config} className="h-72 w-full">
      <LineChart data={data} accessibilityLayer>
        <CartesianGrid vertical={false} />
        <XAxis dataKey="month" tickLine={false} axisLine={false} />
        <YAxis
          tickLine={false}
          axisLine={false}
          width={48}
          tickFormatter={(value: number) => compactMoney.format(value)}
        />
        <ChartTooltip
          content={
            <ChartTooltipContent
              formatter={(value, name) => (
                <div className="flex w-full justify-between gap-4">
                  <span className="text-muted-foreground">
                    {config[name as string]?.label}
                  </span>
                  <span className="font-mono tabular-nums">
                    {formatMoney(Number(value))}
                  </span>
                </div>
              )}
            />
          }
        />
        <ChartLegend content={<ChartLegendContent />} />
        {Object.keys(config).map((key) => (
          <Line
            key={key}
            dataKey={key}
            type="monotone"
            stroke={`var(--color-${key})`}
            strokeWidth={key === TOTAL ? 3 : 2}
            dot={false}
          />
        ))}
      </LineChart>
    </ChartContainer>
  )
}

function categoryName(category: Schemas['CategoryOut'] | null): string {
  return category?.name ?? UNCATEGORIZED
}

function CategoryBreakdown({
  totals,
  month,
}: {
  totals: Schemas['CategoryTotalOut'][]
  month: Month
}) {
  const spent = totals.reduce((sum, t) => sum + Math.max(Number(t.total), 0), 0)
  if (totals.length === 0) {
    return <EmptyState>No hay gastos este mes.</EmptyState>
  }
  const [year, monthNumber] = month.split('-').map(Number)
  const lastDay = new Date(Date.UTC(year, monthNumber, 0)).getUTCDate()
  const range = `date_from=${month}-01&date_to=${month}-${lastDay}`
  return (
    <ul className="space-y-3">
      {totals.map((item) => {
        const total = Number(item.total)
        const share = spent > 0 ? Math.max(total, 0) / spent : 0
        const filter = item.category
          ? `category_id=${item.category.id}`
          : 'uncategorized=true'
        return (
          <li key={item.category?.id ?? 'none'}>
            <Link
              to={`/transactions?${filter}&${range}`}
              className="group block space-y-1"
            >
              <div className="flex items-baseline justify-between gap-2 text-sm">
                <span className="group-hover:underline">
                  {categoryName(item.category)}
                  <span className="ml-2 text-xs text-muted-foreground">
                    {item.count} mov.
                  </span>
                </span>
                <span className="tabular-nums">
                  {formatMoney(total)}
                  <span className="ml-2 inline-block w-10 text-right text-xs text-muted-foreground">
                    {formatPercent(share)}
                  </span>
                </span>
              </div>
              <div className="h-2 rounded-full bg-muted">
                <div
                  className="h-2 rounded-full bg-chart-1"
                  style={{ width: `${share * 100}%` }}
                />
              </div>
            </Link>
          </li>
        )
      })}
    </ul>
  )
}

function Trends({ trends }: { trends: Schemas['CategoryTrendOut'][] }) {
  const { data, config } = useMemo(() => {
    const top = trends.slice(0, TREND_CATEGORIES)
    const rest = trends.slice(TREND_CATEGORIES)
    const series = top.map((trend, index) => ({
      key: `c${index}`,
      label: categoryName(trend.category),
      months: trend.months,
    }))
    if (rest.length > 0) {
      series.push({
        key: 'rest',
        label: 'Resto',
        months: rest[0].months.map((m, index) => ({
          month: m.month,
          amount: String(
            rest.reduce((sum, t) => sum + Number(t.months[index].amount), 0),
          ),
        })),
      })
    }
    const config: ChartConfig = Object.fromEntries(
      series.map((s, index) => [
        s.key,
        {
          label: s.label,
          color:
            s.key === 'rest'
              ? 'var(--muted-foreground)'
              : `var(--chart-${index + 1})`,
        },
      ]),
    )
    const months = trends[0]?.months.map((m) => m.month) ?? []
    const data = months.map((month, index) => ({
      month: formatMonth(month, 'short'),
      ...Object.fromEntries(
        series.map((s) => [s.key, Number(s.months[index].amount)]),
      ),
    }))
    return { data, config }
  }, [trends])
  if (trends.length === 0) {
    return <EmptyState>No hay gastos en estos meses.</EmptyState>
  }
  return (
    <ChartContainer config={config} className="h-72 w-full">
      <LineChart data={data} accessibilityLayer>
        <CartesianGrid vertical={false} />
        <XAxis dataKey="month" tickLine={false} axisLine={false} />
        <YAxis
          tickLine={false}
          axisLine={false}
          width={48}
          tickFormatter={(value: number) => compactMoney.format(value)}
        />
        <ChartTooltip content={<ChartTooltipContent />} />
        <ChartLegend content={<ChartLegendContent />} />
        {Object.keys(config).map((key) => (
          <Line
            key={key}
            dataKey={key}
            type="monotone"
            stroke={`var(--color-${key})`}
            strokeWidth={2}
            dot={false}
          />
        ))}
      </LineChart>
    </ChartContainer>
  )
}

export function DashboardPage() {
  const { $api } = useApi()
  const [month, setMonth] = useState<Month>(currentMonth)
  const monthly = $api.useQuery('get', '/api/dashboard/monthly', {
    params: { query: { from_month: addMonths(month, -11), to_month: month } },
  })
  const categories = $api.useQuery('get', '/api/dashboard/categories', {
    params: { query: { from_month: month, to_month: month, grouping: 'top' } },
  })
  const trends = $api.useQuery('get', '/api/dashboard/trends', {
    params: {
      query: {
        from_month: addMonths(month, -5),
        to_month: month,
        grouping: 'top',
      },
    },
  })
  const budgets = $api.useQuery('get', '/api/budgets/status', {
    params: { query: { month } },
  })
  const balances = $api.useQuery('get', '/api/dashboard/balances', {
    params: { query: { from_month: addMonths(month, -11), to_month: month } },
  })
  const bank = $api.useQuery('get', '/api/bank/status')
  const latestBalance = balances.data?.at(-1)
  const balanceValue = balances.isError
    ? 'No disponible'
    : latestBalance
      ? formatMoney(latestBalance.total)
      : balances.data
        ? '—'
        : 'Cargando…'

  return (
    <>
      <PageHeader
        title="Panel"
        description="Ingresos (abonos) y gastos (cargos)"
        actions={<MonthPicker value={month} onChange={setMonth} />}
      />
      <div className="space-y-6">
        {monthly.isError ? (
          <ErrorAlert error={monthly.error} onRetry={() => monthly.refetch()} />
        ) : monthly.data ? (
          <Kpis
            months={monthly.data}
            budgets={budgets.data?.items}
            balance={balanceValue}
          />
        ) : (
          <LoadingRows rows={2} />
        )}
        <Insights key={month} month={month} />
        <Card>
          <CardHeader>
            <CardTitle>Ingresos y gastos</CardTitle>
            <CardDescription>Últimos 12 meses</CardDescription>
          </CardHeader>
          <CardContent>
            {monthly.data ? (
              <IncomeVsExpenses months={monthly.data} />
            ) : (
              !monthly.isError && <LoadingRows />
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Evolución del saldo</CardTitle>
            <CardDescription>
              A final de cada mes, en total y por cuenta
            </CardDescription>
          </CardHeader>
          <CardContent>
            {balances.isError ? (
              <ErrorAlert error={balances.error} />
            ) : balances.data ? (
              <Balances
                months={balances.data}
                accounts={bank.data?.accounts ?? []}
              />
            ) : (
              <LoadingRows />
            )}
          </CardContent>
        </Card>
        <div className="grid gap-6 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle>Gastos por categoría</CardTitle>
              <CardDescription className="capitalize">
                {formatMonth(month)}
              </CardDescription>
            </CardHeader>
            <CardContent>
              {categories.isError ? (
                <ErrorAlert error={categories.error} />
              ) : categories.data ? (
                <CategoryBreakdown totals={categories.data} month={month} />
              ) : (
                <LoadingRows />
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Tendencia de gastos</CardTitle>
              <CardDescription>Últimos 6 meses por categoría</CardDescription>
            </CardHeader>
            <CardContent>
              {trends.isError ? (
                <ErrorAlert error={trends.error} />
              ) : trends.data ? (
                <Trends trends={trends.data} />
              ) : (
                <LoadingRows />
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </>
  )
}
