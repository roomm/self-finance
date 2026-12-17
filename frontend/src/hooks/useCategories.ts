import { useMemo } from 'react'
import type { Schemas } from '@/api/client'
import { useApi } from '@/api/context'

export type Category = Schemas['CategoryOut']
export type CategoryKind = Schemas['CategoryKind']

export const CATEGORY_KIND_LABELS: Record<CategoryKind, string> = {
  expense: 'Gasto',
  income: 'Ingreso',
  transfer: 'Traspaso',
}

// All categories sorted by path ("Parent > Child")
export function useCategories(kinds?: readonly CategoryKind[]) {
  const { $api } = useApi()
  const query = $api.useQuery('get', '/api/categories')
  const categories = useMemo(
    () =>
      (query.data ?? [])
        .filter((category) => !kinds || kinds.includes(category.kind))
        .sort((a, b) => a.path.localeCompare(b.path, 'es')),
    [query.data, kinds],
  )
  return { ...query, categories }
}
