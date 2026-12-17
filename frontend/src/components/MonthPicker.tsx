import { ChevronLeftIcon, ChevronRightIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { addMonths, formatMonth, type Month } from '@/lib/format'

export function MonthPicker({
  value,
  onChange,
}: {
  value: Month
  onChange: (month: Month) => void
}) {
  return (
    <div className="flex items-center gap-1">
      <Button
        variant="outline"
        size="icon-sm"
        aria-label="Mes anterior"
        onClick={() => onChange(addMonths(value, -1))}
      >
        <ChevronLeftIcon />
      </Button>
      <span
        className="min-w-36 text-center text-sm font-medium capitalize"
        aria-live="polite"
      >
        {formatMonth(value)}
      </span>
      <Button
        variant="outline"
        size="icon-sm"
        aria-label="Mes siguiente"
        onClick={() => onChange(addMonths(value, 1))}
      >
        <ChevronRightIcon />
      </Button>
    </div>
  )
}
