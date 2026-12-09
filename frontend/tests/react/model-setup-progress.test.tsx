import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ModelSetupProgress from '../../src/ModelSetupProgress'

afterEach(() => {
  cleanup()
  document.body.replaceChildren()
  vi.unstubAllGlobals()
})

function progressMount() {
  const mount = document.createElement('div')
  mount.id = 'modelSetupProgress'
  document.body.append(mount)
  return mount
}

describe('React model setup progress', () => {
  it('requests cancellation for an active GGUF download and polls the Rust job endpoint', async () => {
    const mount = progressMount()
    const fetchMock = vi.fn()
      .mockResolvedValueOnce({ ok: true, json: async () => ({ job_id: 'a'.repeat(32), model_name: 'tiny-q4', kind: 'llama_cpp_pull', status: 'running', phase: 'download', progress: 'Downloading', progress_percent: 10, resumable: true }) })
      .mockResolvedValueOnce({ ok: true, json: async () => ({ job_id: 'a'.repeat(32), status: 'cancelling', progress: 'Cancellation requested…' }) })
    vi.stubGlobal('fetch', fetchMock)
    render(<ModelSetupProgress mount={mount} initialState={{ job_id: 'a'.repeat(32), model_name: 'tiny-q4', kind: 'llama_cpp_pull', status: 'running', phase: 'download', progress: 'Downloading', progress_percent: 10, resumable: true }} />)

    expect(await screen.findByText('Downloading')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Cancel download' }))
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2))
    expect(fetchMock.mock.calls[1][0]).toBe(`/api/models/install/${'a'.repeat(32)}/cancel`)
    expect(fetchMock.mock.calls[1][1]).toMatchObject({ method: 'POST' })
  })

  it('offers resume for a retained cancelled download', async () => {
    const mount = progressMount()
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ job_id: 'b'.repeat(32), model_name: 'tiny-q4', kind: 'llama_cpp_pull', status: 'queued', phase: 'preflight', progress: 'Resuming', progress_percent: 2, resumable: true }) })
    vi.stubGlobal('fetch', fetchMock)
    render(<ModelSetupProgress mount={mount} initialState={{ job_id: 'b'.repeat(32), model_name: 'tiny-q4', kind: 'llama_cpp_pull', status: 'cancelled', phase: 'cancelled', progress: 'Cancelled', progress_percent: 10, resumable: true }} />)

    fireEvent.click(screen.getByRole('button', { name: 'Resume download' }))
    await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce())
    expect(fetchMock.mock.calls[0][0]).toBe(`/api/models/install/${'b'.repeat(32)}/resume`)
    expect(fetchMock.mock.calls[0][1]).toMatchObject({ method: 'POST' })
  })
})
