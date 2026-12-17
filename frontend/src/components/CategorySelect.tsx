import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { useCategories, type CategoryKind } from '@/hooks/useCategories'
import { cn } from '@/lib/utils'

export const NO_CATEGORY = 'none'

export function CategorySelect({
  value,
  onChange,
  kinds,
  noneLabel,
  placeholder = 'Elige una categoría',
  className,
  id,
  disabled,
  defaultOpen,
  onOpenChange,
  'aria-label': ariaLabel,
}: {
  value: number | null
  onChange: (categoryId: number | null) => void
  kinds?: readonly CategoryKind[]
  // Offers an option for "no category" with this label
  noneLabel?: string
  placeholder?: string
  className?: string
  id?: string
  disabled?: boolean
  defaultOpen?: boolean
  onOpenChange?: (open: boolean) => void
  'aria-label'?: string
}) {
  const { categories, isPending } = useCategories(kinds)
  const selected =
    value === null
      ? noneLabel !== undefined
        ? NO_CATEGORY
        : ''
      : String(value)
  return (
    <Select
      value={selected}
      onValueChange={(next) =>
        onChange(next === NO_CATEGORY ? null : Number(next))
      }
      disabled={disabled || isPending}
      defaultOpen={defaultOpen}
      onOpenChange={onOpenChange}
    >
      <SelectTrigger
        id={id}
        aria-label={ariaLabel}
        className={cn('w-full min-w-48', className)}
      >
        <SelectValue placeholder={placeholder} />
      </SelectTrigger>
      <SelectContent>
        {noneLabel !== undefined && (
          <SelectItem value={NO_CATEGORY}>{noneLabel}</SelectItem>
        )}
        {categories.map((category) => (
          <SelectItem key={category.id} value={String(category.id)}>
            {category.path}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
