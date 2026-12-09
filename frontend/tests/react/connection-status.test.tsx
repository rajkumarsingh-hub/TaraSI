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
