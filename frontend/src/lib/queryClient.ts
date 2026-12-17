import { MutationCache, QueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { errorMessage } from '@/api/errors'

// Any change can affect totals, budgets and the review queue: refetch it all
export function createQueryClient(): QueryClient {
  const queryClient: QueryClient = new QueryClient({
    defaultOptions: {
      queries: { staleTime: 30_000, retry: 1, refetchOnWindowFocus: false },
    },
    mutationCache: new MutationCache({
      onSuccess: () => queryClient.invalidateQueries(),
      onError: (error) =>
        toast.error('No se pudo guardar', { description: errorMessage(error) }),
    }),
  })
  return queryClient
}
