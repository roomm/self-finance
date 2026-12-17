import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Schemas } from '@/api/client'
import { Reply } from '@/test/mockApi'
import { renderApp } from '@/test/render'

function goal(
  id: number,
  name: string,
  progress: Partial<Schemas['GoalProgressOut']>,
): Schemas['GoalOut'] {
  return {
    id,
    name,
    target_amount: '6000',
    target_date: '2027-06-30',
    current_amount: '1500',
    progress: {
      ratio: '0.25',
      remaining: '4500',
      months_left: 10,
      monthly_contribution: '450',
      status: 'in_progress',
      ...progress,
    },
  }
}

const handlers = {
  'GET /api/goals': [
    goal(1, 'Fondo de emergencia', {}),
    goal(2, 'Viaje', { status: 'achieved', ratio: '1', remaining: '0' }),
  ],
}

describe('GoalsPage', () => {
  it('shows the monthly plan of each goal', async () => {
    renderApp('/goals', handlers)
    expect(
      await screen.findByText(/Aporta 450,00\s€ al mes durante 10 meses\./),
    ).toBeInTheDocument()
    expect(screen.getByText('¡Objetivo conseguido!')).toBeInTheDocument()
  })

  it('records a withdrawal', async () => {
    const { api, user } = renderApp('/goals', {
      ...handlers,
      'POST /api/goals/{goal_id}/contributions': goal(1, 'Fondo', {}),
    })
    const [contribute] = await screen.findAllByRole('button', {
      name: 'Aportar',
    })
    await user.click(contribute)
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Importe (€)'), '-100')
    await user.click(within(dialog).getByRole('button', { name: 'Guardar' }))
    expect(await screen.findByText('Retirada guardada')).toBeInTheDocument()
    const [call] = api.callsTo('POST /api/goals/{goal_id}/contributions')
    expect(call.path).toBe('/api/goals/1/contributions')
    expect(call.body).toEqual({ amount: '-100' })
  })

  it('reports errors from the backend', async () => {
    const { user } = renderApp('/goals', {
      ...handlers,
      'POST /api/goals': new Reply(422, {
        detail: [
          { loc: ['body'], msg: 'Target date is in the past', type: 'x' },
        ],
      }),
    })
    await user.click(
      await screen.findByRole('button', { name: 'Nuevo objetivo' }),
    )
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Nombre'), 'Coche')
    await user.type(
      within(dialog).getByLabelText('Importe objetivo (€)'),
      '9000',
    )
    await user.click(within(dialog).getByRole('button', { name: 'Guardar' }))
    expect(await screen.findByText('No se pudo guardar')).toBeInTheDocument()
    expect(screen.getByText('Target date is in the past')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('dialog')).toBeInTheDocument())
  })
})
