import { cleanup, fireEvent, render, screen, waitFor, act } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ConversationList from '../../src/ConversationList'

afterEach(() => { cleanup(); document.body.replaceChildren(); vi.unstubAllGlobals() })

function mountList() {
  const mount = document.createElement('div')
  mount.id = 'chatList'
  document.body.append(mount)
  return mount
}

function stubWindowFetch(fetch: typeof window.fetch) {
  Object.defineProperty(window, 'fetch', { configurable: true, value: fetch })
}

describe('React conversation sidebar', () => {
  it('announces readiness only after installing the startup refresh listener', async () => {
    const mount = mountList()
    const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ conversations: [{ id: 'startup', title: 'Loaded at startup' }] }) })
    vi.stubGlobal('fetch', fetch)
    stubWindowFetch(fetch as typeof window.fetch)
    let readyId = ''
    const onReady = (event: Event) => { readyId = (event as CustomEvent<{ id: string }>).detail.id }
    document.addEventListener('tara:conversation-list-ready', onReady, { once: true })
    render(<ConversationList mount={mount} />)
    expect(readyId).toBe('chatList')
    expect(mount.dataset.reactConversationList).toBe('true')
    await act(async () => { document.dispatchEvent(new CustomEvent('tara:conversation-list-load-request', { detail: {} })) })
    expect(await screen.findByRole('button', { name: 'Loaded at startup' })).toBeTruthy()
  })

  it('renders readable titles and requests the selected conversation', () => {
    const mount = mountList()
    const requested = vi.fn()
    document.addEventListener('tara:conversation-row-open', requested)
    render(<ConversationList mount={mount} initialState={{ conversations: [
      { id: 'old', title: 'Before migration' }, { id: 'new', title: 'Latest chat' },
    ], activeId: 'old', workingIds: [] }} />)
    expect(screen.getAllByRole('listitem')).toHaveLength(2)
    expect(screen.getByRole('button', { name: 'Before migration' }).getAttribute('aria-current')).toBe('true')
    fireEvent.click(screen.getByRole('button', { name: 'Latest chat' }))
    expect(requested).toHaveBeenCalledOnce()
    expect((requested.mock.calls[0][0] as CustomEvent).detail.id).toBe('new')
  })

  it('ignores sibling list updates and applies state updates for its own mount', async () => {
    const mount = mountList()
    const sibling = document.createElement('div')
    document.body.append(sibling)
    render(<ConversationList mount={mount} initialState={{ conversations: [{ id: '1', title: 'Kept' }], activeId: '', workingIds: [] }} />)
    await act(async () => {
      sibling.dispatchEvent(new CustomEvent('tara:conversation-list-state', { bubbles: true, detail: { conversations: [], activeId: '', workingIds: [] } }))
    })
    expect(document.querySelector('button[title="Kept"]')).not.toBeNull()
    await act(async () => {
      mount.dispatchEvent(new CustomEvent('tara:conversation-list-state', { bubbles: true, detail: { conversations: [{ id: '2', title: 'Refreshed title' }], activeId: '2', workingIds: [] } }))
    })
    expect(screen.getByRole('button', { name: 'Refreshed title' }).getAttribute('aria-current')).toBe('true')
  })

  it('loads conversations on request and recovers from load errors with Retry', async () => {
    const mount = mountList()
    const fetch = vi.fn().mockResolvedValueOnce({ ok: false, json: async () => ({ error: 'Offline' }) })
      .mockResolvedValueOnce({ ok: true, json: async () => ({ conversations: [{ id: '3', title: 'Recovered chat' }] }) })
    vi.stubGlobal('fetch', fetch)
    stubWindowFetch(fetch as typeof window.fetch)
    render(<ConversationList mount={mount} />)
    await act(async () => { document.dispatchEvent(new CustomEvent('tara:conversation-list-load-request', { detail: {} })) })
    expect((await screen.findByRole('note')).textContent).toContain('Couldn’t load saved conversations')
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(document.querySelector('button[title="Recovered chat"]')).not.toBeNull())
  })

  it('deletes once, updates the row immediately, and waits for refresh completion', async () => {
    const mount = mountList()
    const confirmMount = document.createElement('div')
    confirmMount.id = 'confirmDialogMount'
    document.body.append(confirmMount)
    const toast = document.createElement('div'); toast.id = 'toast'; document.body.append(toast)
    const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ temporary_artifacts_removed: 0 }) })
    vi.stubGlobal('fetch', fetch)
    stubWindowFetch(fetch as typeof window.fetch)
    render(<ConversationList mount={mount} initialState={{ conversations: [{ id: 'x', title: 'Remove me' }], activeId: '', workingIds: [] }} />)
    const onConfirm = (event: Event) => {
      const id = (event as CustomEvent<{ id: number }>).detail.id
      confirmMount.dispatchEvent(new CustomEvent('tara:confirm-dialog-result', { detail: { id, value: true } }))
    }
    confirmMount.addEventListener('tara:confirm-dialog-open', onConfirm)
    const onDeleted = (event: Event) => {
      const detail = (event as CustomEvent<{ refreshComplete: { resolve: () => void } }>).detail
      detail.refreshComplete.resolve()
    }
    document.addEventListener('tara:conversation-deleted', onDeleted)
    fireEvent.click(screen.getByRole('button', { name: 'Delete conversation: Remove me' }))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Remove me' })).toBeNull())
    expect(fetch).toHaveBeenCalledWith('/api/conversations/x', { method: 'DELETE' })
  })

  it('renames a row through the persisted API and handles an empty title safely', async () => {
    const mount = mountList()
    const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ conversation: { id: 'r', title: 'Renamed' } }) })
    vi.stubGlobal('fetch', fetch)
    stubWindowFetch(fetch as typeof window.fetch)
    render(<ConversationList mount={mount} initialState={{ conversations: [{ id: 'r', title: 'Original' }], activeId: '', workingIds: [] }} />)
    fireEvent.click(screen.getByRole('button', { name: 'Rename conversation: Original' }))
    const input = screen.getByRole('textbox') as HTMLInputElement
    input.value = ''
    fireEvent.submit(input.closest('form')!)
    expect(fetch).not.toHaveBeenCalled()
    fireEvent.input(input, { target: { value: 'Renamed' } })
    fireEvent.submit(input.closest('form')!)
    await waitFor(() => expect(document.querySelector('button[title="Renamed"]')).not.toBeNull())
    expect(fetch).toHaveBeenCalledWith('/api/conversations/rename', expect.objectContaining({ method: 'POST' }))
  })

  it('copies conversation history through the local clipboard API when browser clipboard is unavailable', async () => {
    const mount = mountList()
    const fetch = vi.fn(async (url: string) => url.startsWith('/api/history')
      ? { ok: true, json: async () => ({ messages: [{ user: 'Hi', assistant: 'Hello' }] }) }
      : { ok: true, json: async () => ({}) })
    vi.stubGlobal('fetch', fetch)
    stubWindowFetch(fetch as typeof window.fetch)
    const toast = document.createElement('div'); toast.id = 'toast'; document.body.append(toast)
    render(<ConversationList mount={mount} initialState={{ conversations: [{ id: 'c', title: 'Copy source' }], activeId: '', workingIds: [] }} />)
    fireEvent.click(screen.getByRole('button', { name: 'Copy conversation: Copy source' }))
    await waitFor(() => expect(fetch).toHaveBeenCalledWith('/api/clipboard', expect.objectContaining({ method: 'POST' })))
    expect(JSON.parse(String(fetch.mock.calls[1]?.[1]?.body))).toEqual({ text: 'You: Hi\n\nTara: Hello' })
  })
})
