import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ConversationHistory from '../../src/ConversationHistory'

afterEach(() => {
  cleanup()
  document.body.replaceChildren()
  vi.unstubAllGlobals()
})

function renderSavedPair() {
  const mount = document.createElement('div')
  mount.id = 'conversationHistoryMount'
  const confirmation = document.createElement('div')
  confirmation.id = 'confirmDialogMount'
  const toast = document.createElement('div')
  toast.id = 'toast'
  document.body.append(mount, confirmation, toast)
  const confirmRequested = vi.fn()
  confirmation.addEventListener('tara:confirm-dialog-open', event => {
    const detail = (event as CustomEvent<{ id: number }>).detail
    confirmRequested(detail)
    confirmation.dispatchEvent(new CustomEvent('tara:confirm-dialog-result', { detail: { id: detail.id, value: true } }))
  })
  render(<ConversationHistory mount={mount} />)
  act(() => mount.dispatchEvent(new CustomEvent('tara:conversation-history-render', {
    detail: {
      conversationId: 'conversation-1',
      messages: [{ id: 42, user: 'Keep this pair?', assistant: 'Here is the reply.', created_at: 1 }],
    },
  })))
  return { mount, confirmRequested, toast }
}

describe('saved message pair deletion', () => {
  it('deletes the selected pair and removes it from the displayed history', async () => {
    const { confirmRequested } = renderSavedPair()
    const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ deleted: true, episode_id: 42 }) })
    vi.stubGlobal('fetch', fetch)
    Object.defineProperty(window, 'fetch', { configurable: true, value: fetch })

    fireEvent.click(screen.getByRole('button', { name: 'Delete your message and Tara’s reply' }))

    await waitFor(() => expect(fetch).toHaveBeenCalledWith('/api/conversations/conversation-1/messages/42', { method: 'DELETE' }))
    await waitFor(() => expect(screen.queryByText('Keep this pair?')).toBeNull())
    expect(confirmRequested).toHaveBeenCalledOnce()
  })

  it('keeps the pair and re-enables deletion when the request fails', async () => {
    const { toast } = renderSavedPair()
    const shown = vi.fn()
    toast.addEventListener('tara:toast-show', shown)
    const fetch = vi.fn().mockResolvedValue({ ok: false, json: async () => ({ error: 'Encrypted storage is unavailable.' }) })
    vi.stubGlobal('fetch', fetch)
    Object.defineProperty(window, 'fetch', { configurable: true, value: fetch })

    const button = screen.getByRole('button', { name: 'Delete your message and Tara’s reply' })
    fireEvent.click(button)

    await waitFor(() => expect(button.disabled).toBe(false))
    expect(screen.getByText('Keep this pair?')).toBeTruthy()
    expect((shown.mock.calls[0][0] as CustomEvent<{ message: string }>).detail.message).toContain('Encrypted storage is unavailable.')
  })
})
