import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import InstalledModelList from '../../src/InstalledModelList'
import SpeakerProfileList from '../../src/SpeakerProfileList'

afterEach(() => {
  cleanup()
  document.body.replaceChildren()
  vi.unstubAllGlobals()
  delete (window as Window & { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__
})

function addDialog(id: string, eventName: string, resultName: string, value: unknown) {
  const mount = document.createElement('div')
  mount.id = id
  mount.addEventListener(eventName, (event) => {
    const detail = (event as CustomEvent<{ id: number }>).detail
    mount.dispatchEvent(new CustomEvent(resultName, { detail: { id: detail.id, value } }))
  })
  document.body.append(mount)
  return mount
}

describe('desktop settings authorization prompts', () => {
  it('uses the Rust approval for model removal without asking again in the React modal', async () => {
    Object.defineProperty(window, '__TAURI_INTERNALS__', { configurable: true, value: {} })
    const mount = document.createElement('div')
    const dialog = addDialog('confirmDialogMount', 'tara:confirm-dialog-open', 'tara:confirm-dialog-result', true)
    const prompt = vi.fn()
    dialog.addEventListener('tara:confirm-dialog-open', prompt)
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ model_name: 'llama3:8b' }) })))
    render(<InstalledModelList mount={mount} initialModels={[{ name: 'llama3:8b', status: 'Installed', disabled: false, title: 'Remove model' }]} />)

    fireEvent.click(screen.getByRole('button', { name: 'Remove' }))
    await waitFor(() => expect(fetch).toHaveBeenCalledWith('/api/models/uninstall', expect.objectContaining({ method: 'POST' })))
    expect(prompt).not.toHaveBeenCalled()
  })

  it('keeps the admin password step but delegates enrollment-delete confirmation to Rust', async () => {
    Object.defineProperty(window, '__TAURI_INTERNALS__', { configurable: true, value: {} })
    const mount = document.createElement('ul')
    document.body.append(mount)
    const confirmation = addDialog('confirmDialogMount', 'tara:confirm-dialog-open', 'tara:confirm-dialog-result', true)
    const confirm = vi.fn()
    confirmation.addEventListener('tara:confirm-dialog-open', confirm)
    const passwordMount = addDialog('adminPasswordDialogMount', 'tara:admin-password-open', 'tara:admin-password-result', 'admin-secret')
    const adminPrompt = vi.fn()
    passwordMount.addEventListener('tara:admin-password-open', adminPrompt)
    const calls: Array<[string, RequestInit | undefined]> = []
    vi.stubGlobal('fetch', vi.fn(async (url: string, options?: RequestInit) => {
      calls.push([url, options])
      return { ok: true, json: async () => ({}) }
    }))
    render(<SpeakerProfileList mount={mount} initialState={{
      profiles: [{ id: 'profile-a', name: 'Mina', languages: ['en'] }],
      adminConfigured: true,
      languageNames: { en: 'English' },
    }} />)

    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(calls.some(([url]) => url === '/api/voice/enrollments/delete')).toBe(true))
    expect(adminPrompt).toHaveBeenCalledOnce()
    expect(confirm).not.toHaveBeenCalled()
    const body = JSON.parse(String(calls.find(([url]) => url === '/api/voice/enrollments/delete')?.[1]?.body))
    expect(body).toEqual({ profile_id: 'profile-a', language: 'en', password: 'admin-secret' })
  })
})
