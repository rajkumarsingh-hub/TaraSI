import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ConnectionStatus from '../../src/ConnectionStatus'

afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals() })

describe('connection status', () => {
  it('shows the backend and model readiness response', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ ok: true, model: 'qwen3.5:9b', ollama_ready: true, ollama_installed: true }),
    }))
    render(<ConnectionStatus mount={document.createElement('div')} />)
    expect((await screen.findByRole('status')).textContent).toContain('Ready · qwen3.5:9b · Ollama')
  })

  it('reports the selected llama.cpp model as loading and then ready', async () => {
    const fetchHealth = vi.fn()
      .mockResolvedValueOnce({ ok: true, json: async () => ({ ok: true, model: 'llama.cpp:smolvlm-q8', model_provider: 'llama.cpp', llama_cpp_ready: false, llama_cpp_installed: true }) })
      .mockResolvedValueOnce({ ok: true, json: async () => ({ ok: true, model: 'llama.cpp:smolvlm-q8', model_provider: 'llama.cpp', llama_cpp_ready: true, llama_cpp_installed: true }) })
    vi.stubGlobal('fetch', fetchHealth)
    vi.useFakeTimers()
    render(<ConnectionStatus mount={document.createElement('div')} />)
    await act(async () => { await Promise.resolve() })
    expect(screen.getByRole('status').textContent).toContain('Tara running · loading smolvlm-q8 · llama.cpp')
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); await Promise.resolve() })
    expect(screen.getByRole('status').textContent).toContain('Ready · smolvlm-q8 · llama.cpp')
  })

  it('leaves Connecting and reports disconnected when the health bridge never responds', async () => {
    vi.useFakeTimers()
    vi.stubGlobal('fetch', vi.fn(() => new Promise(() => {})))
    const mount = document.createElement('div')
    render(<ConnectionStatus mount={mount} />)
    expect(screen.getByRole('status').textContent).toContain('Connecting…')
    await act(async () => { await vi.advanceTimersByTimeAsync(300_000) })
    expect(screen.getByRole('status').textContent).toContain('Tara disconnected')
    expect(mount.classList.contains('disconnected')).toBe(true)
  })
})
