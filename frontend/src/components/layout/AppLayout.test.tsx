import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { bankStatus, page } from '@/test/fixtures'
import { renderApp } from '@/test/render'

describe('AppLayout', () => {
  it('shows the navigation and the pending review count', async () => {
    renderApp('/missing', { 'GET /api/review': page([], 7) })
    const nav = screen.getByRole('navigation', { name: 'Principal' })
    for (const label of ['Panel', 'Movimientos', 'Revisión', 'Ajustes']) {
      expect(within(nav).getByRole('link', { name: new RegExp(label) }))
    }
    expect(await within(nav).findByLabelText('pendientes')).toHaveTextContent(
      '7',
    )
    expect(screen.getByText('Página no encontrada')).toBeInTheDocument()
  })

  it('warns when no bank is connected', async () => {
    renderApp('/missing', {
      'GET /api/bank/status': bankStatus({ connected: false, accounts: [] }),
    })
    const banner = await screen.findByRole('alert')
    expect(banner).toHaveTextContent('No hay ningún banco conectado')
    expect(
      within(banner).getByRole('link', { name: 'Ajustes' }),
    ).toHaveAttribute('href', '/settings')
  })

  it('warns when the consent expires soon', async () => {
    renderApp('/missing', {
      'GET /api/bank/status': bankStatus({ expires_soon: true, days_left: 5 }),
    })
    expect(
      await screen.findByText('El acceso al banco caduca en 5 días'),
    ).toBeInTheDocument()
  })

  it('reports the bank callback and clears it from the URL', async () => {
    const { router } = renderApp('/missing?bank=error&reason=access_denied')
    expect(
      await screen.findByText('No se pudo conectar el banco'),
    ).toBeInTheDocument()
    expect(
      screen.getByText('Has cancelado la autorización en el banco.'),
    ).toBeInTheDocument()
    expect(router.state.location.search).toBe('')
  })
})
