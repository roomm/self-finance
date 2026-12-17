import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { Schemas } from '@/api/client'
import { redirectTo } from '@/lib/navigation'
import { Reply } from '@/test/mockApi'
import { renderApp } from '@/test/render'

vi.mock('@/lib/navigation', () => ({ redirectTo: vi.fn() }))

function run(overrides: Partial<Schemas['SyncRunOut']>): Schemas['SyncRunOut'] {
  return {
    id: 1,
    account_id: 1,
    started_at: '2026-08-01T08:00:00Z',
    finished_at: '2026-08-01T08:00:05Z',
    status: 'success',
    fetched_count: 40,
    inserted_count: 0,
    error: null,
    ...overrides,
  }
}

const aiSettings: Schemas['AISettingsOut'] = {
  effective: {
    llm_provider: 'openrouter',
    openrouter_model: 'openai/gpt-oss-20b',
    llamacpp_model: 'qwen3',
    confidence_threshold: '0.7',
  },
  overrides: { openrouter_model: 'custom/model' },
  ai_enabled: true,
}

const handlers = {
  'GET /api/sync/runs': [run({})],
  'GET /api/settings/ai': aiSettings,
  'PUT /api/settings/ai': aiSettings,
}

describe('SettingsPage', () => {
  it('shows the consent and the accounts', async () => {
    renderApp('/settings', handlers)
    expect(
      await screen.findByText(
        /Conectado a Banco Sabadell hasta el .* \(120 días\)/,
      ),
    ).toBeInTheDocument()
    expect(screen.getByText('Cuenta Online')).toBeInTheDocument()
    expect(await screen.findByText('0 nuevos de 40')).toBeInTheDocument()
    expect(screen.getAllByText('Correcta')).toHaveLength(2)
  })

  it('takes an account out of the dashboard', async () => {
    const { api, user } = renderApp('/settings', {
      ...handlers,
      'PUT /api/bank/accounts/{account_id}': {
        id: 1,
        name: 'Cuenta Online',
        iban: 'ES7600810000000000000001',
        currency: 'EUR',
        ignored: true,
      },
    })
    const toggle = await screen.findByRole('switch', {
      name: 'Incluir Cuenta ···0001 en el panel',
    })
    expect(toggle).toBeChecked()
    await user.click(toggle)
    expect(
      await screen.findByText('Cuenta ignorada en el panel y los presupuestos'),
    ).toBeInTheDocument()
    const [call] = api.callsTo('PUT /api/bank/accounts/{account_id}')
    expect(call.path).toBe('/api/bank/accounts/1')
    expect(call.body).toEqual({ ignored: true })
  })

  it('sends the user to the bank to authorize', async () => {
    const { api, user } = renderApp('/settings', {
      ...handlers,
      'POST /api/bank/auth': { url: 'https://bank.example/auth' },
    })
    await user.click(
      await screen.findByRole('button', { name: 'Volver a autorizar' }),
    )
    await waitFor(() =>
      expect(redirectTo).toHaveBeenCalledWith('https://bank.example/auth'),
    )
    expect(api.callsTo('POST /api/bank/auth')[0].body).toEqual({
      aspsp_name: 'Banco Sabadell',
      aspsp_country: 'ES',
    })
  })

  it('syncs and reports the new transactions', async () => {
    let synced = false
    const { user } = renderApp('/settings', {
      ...handlers,
      'POST /api/sync': () => {
        synced = true
        return new Reply(202, { status: 'started' })
      },
      'GET /api/sync/runs': () =>
        synced
          ? [
              run({
                id: 2,
                started_at: new Date().toISOString(),
                inserted_count: 3,
              }),
              run({}),
            ]
          : [run({})],
    })
    await user.click(
      await screen.findByRole('button', { name: 'Sincronizar ahora' }),
    )
    expect(
      await screen.findByText('Sincronización completada'),
    ).toBeInTheDocument()
    expect(screen.getByText('3 movimientos nuevos.')).toBeInTheDocument()
  })

  it('saves AI overrides and leaves the rest to the .env', async () => {
    const { api, user } = renderApp('/settings', handlers)
    const model = await screen.findByLabelText('Modelo de OpenRouter')
    expect(model).toHaveValue('custom/model')
    expect(screen.getByLabelText('Modelo de llama.cpp')).toHaveAttribute(
      'placeholder',
      'qwen3',
    )
    await user.click(screen.getByRole('combobox', { name: 'Proveedor' }))
    await user.click(
      await screen.findByRole('option', { name: 'llama.cpp (local)' }),
    )
    await user.clear(model)
    await user.type(screen.getByLabelText('Umbral de confianza'), '0.8')
    await user.click(screen.getByRole('button', { name: 'Guardar' }))
    expect(
      await screen.findByText('Ajustes de IA guardados'),
    ).toBeInTheDocument()
    expect(api.callsTo('PUT /api/settings/ai')[0].body).toEqual({
      llm_provider: 'llamacpp',
      openrouter_model: null,
      llamacpp_model: null,
      confidence_threshold: '0.8',
    })
  })

  it('rejects a threshold out of range', async () => {
    const { user } = renderApp('/settings', handlers)
    await user.type(await screen.findByLabelText('Umbral de confianza'), '1.5')
    const form = screen.getByRole('button', { name: 'Guardar' })
    expect(form).toBeDisabled()
    await user.click(
      screen.getByRole('button', { name: 'Usar los valores del .env' }),
    )
    expect(form).toBeEnabled()
    expect(screen.getByLabelText('Modelo de OpenRouter')).toHaveValue('')
    expect(within(document.body).getByText('IA activa')).toBeInTheDocument()
  })
})
