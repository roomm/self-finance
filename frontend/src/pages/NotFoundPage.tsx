import { Link } from 'react-router'
import { Button } from '@/components/ui/button'

export function NotFoundPage() {
  return (
    <div className="py-16 text-center">
      <h1 className="font-heading text-2xl font-semibold">
        Página no encontrada
      </h1>
      <Button asChild variant="link">
        <Link to="/">Volver al panel</Link>
      </Button>
    </div>
  )
}
