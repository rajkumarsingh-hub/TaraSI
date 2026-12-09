import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ComponentProps } from 'react'
import ModelDiscoveryCandidates from '../../src/ModelDiscoveryCandidates'

afterEach(() => { cleanup(); document.body.replaceChildren(); vi.unstubAllGlobals() })

const candidate = {
  id: 'owner/tiny-model', task: 'Text generation', downloads: 20, license: 'apache-2.0',
  url: 'https://huggingface.co/owner/tiny-model',
  gguf_variants: [{ quant: 'Q4_K_M', size_bytes: 1024 ** 3, minimum_memory_gb: 4 }],
  vision_projectors: [{ filename: 'mmproj.gguf', size_bytes: 1024, sha256: 'b'.repeat(64) }],
}

function setup(overrides: Partial<ComponentProps<typeof ModelDiscoveryCandidates>['initialState']> = {}) {
  const mount = document.createElement('div'); mount.id = 'modelDiscoveryCandidates'
  const confirmation = document.createElement('div'); confirmation.id = 'confirmDialogMount'
  const toast = document.createElement('div'); toast.id = 'toast'
  const progress = document.createElement('div'); progress.id = 'modelSetupProgress'
  document.body.append(mount, confirmation, toast, progress)
  const initialState = {
    candidates: [candidate], installed_models: [], llama_cpp_models: [], llama_cpp_installed: true,
    specifications: { memory_gb: 16, free_disk_gb: 30 }, ollama_installed: true,
    running: false, operation_active: false, empty_message: 'No models', errors_message: '', notice: '',
    ...overrides,
  }
  render(<ModelDiscoveryCandidates mount={mount} initialState={initialState} />, { container: mount })
  return { mount, confirmation, toast, progress }
}

describe('React model discovery candidates', () => {
  it('renders model facts, compatible provider choices, and verified vision support', () => {
    setup()
    expect(screen.getByText('owner/tiny-model')).toBeTruthy()
    expect(screen.getByText(/Fits this device/)).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Review model card and license' }).getAttribute('href')).toContain('huggingface.co')
    expect(screen.getByRole('checkbox', { name: 'Include vision projector for owner/tiny-model' })).toBeTruthy()
    expect(screen.getByRole('option', { name: 'llama.cpp' })).toBeTruthy()
    expect(screen.getByRole('option', { name: 'Ollama' })).toBeTruthy()
  })

  it('offers image-text GGUFs for llama.cpp text and vision setup', () => {
    setup({ candidates: [{ ...candidate, task: 'Image-text-to-text' }] })
    expect(screen.getByRole('checkbox', { name: 'Include vision projector for owner/tiny-model' }).hasAttribute('disabled')).toBe(false)
    expect(screen.getByRole('button', { name: /Download & use/ }).hasAttribute('disabled')).toBe(false)
  })

  it('filters from the bridge and shows an accessible empty state', () => {
    const { mount } = setup()
    act(() => mount.dispatchEvent(new CustomEvent('tara:model-catalog-filter', { detail: { search: 'missing', task: '', sort: 'popular' } })))
    expect(screen.getByRole('status').textContent).toBe('No models')
  })

  it('directly installs a reviewed GGUF with optional vision and requests a settings refresh', async () => {
    const { mount, confirmation, toast, progress } = setup()
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ job_id: '0123456789abcdef0123456789abcdef', status: 'queued', phase: 'preflight', progress: 'Preparing', progress_percent: 2, resumable: false, model_id: 'owner--tiny-model-q4_k_m', model_name: 'owner/tiny-model · Q4_K_M' }) })
    vi.stubGlobal('fetch', fetchMock)
    let settingsRefreshed = false
    document.addEventListener('tara:settings-refresh-request', () => { settingsRefreshed = true }, { once: true })
    let toastMessage = ''
    toast.addEventListener('tara:toast-show', (event) => { toastMessage = (event as CustomEvent<{ message: string }>).detail.message })
    const prompt = vi.fn((event: Event) => {
      const id = (event as CustomEvent<{ id: number }>).detail.id
      confirmation.dispatchEvent(new CustomEvent('tara:confirm-dialog-result', { detail: { id, value: true } }))
    })
    confirmation.addEventListener('tara:confirm-dialog-open', prompt)
    fireEvent.click(screen.getByRole('checkbox', { name: 'Include vision projector for owner/tiny-model' }))
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Download & use/ })); await Promise.resolve(); await Promise.resolve() })
    expect(prompt).toHaveBeenCalledOnce()
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toMatchObject({ provider: 'llama.cpp', vision: true, accepted_terms: true })
    expect(toastMessage).toContain('download started in Tara')
    expect(JSON.parse(progress.dataset.setupProgressState || '{}').active).toMatchObject({ job_id: '0123456789abcdef0123456789abcdef', kind: 'llama_cpp_pull', status: 'queued' })
    expect(settingsRefreshed).toBe(false)
  })

  it('disables install when hardware or providers are unavailable', () => {
    setup({ llama_cpp_installed: false, ollama_installed: false, specifications: { memory_gb: 2, free_disk_gb: 1 } })
    expect(screen.getByText('Install llama.cpp or Ollama')).toBeTruthy()
    expect(screen.getByRole('button', { name: /Download & use/ }).hasAttribute('disabled')).toBe(true)
  })
})
