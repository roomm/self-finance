import { cn } from '@/lib/utils'
import { formatMoney } from '@/lib/format'

// Signed amounts: credits in green, debits in the default color
export function Amount({
  value,
  currency = 'EUR',
  className,
}: {
  value: string | number
  currency?: string
  className?: string
}) {
  const positive = Number(value) > 0
  return (
    <span
      className={cn(
        'whitespace-nowrap tabular-nums',
        positive && 'text-income',
        className,
      )}
    >
      {positive && '+'}
      {formatMoney(value, currency)}
    </span>
  )
}
