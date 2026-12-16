import { cleanup, fireEvent, render, screen, waitFor, act } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { invoke } from '@tauri-apps/api/core'
import ConversationList from '../../src/ConversationList'

vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn() }))

afterEach(() => {
  cleanup(); document.body.replaceChildren(); vi.unstubAllGlobals()
  delete (window as Window & { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__
  vi.mocked(invoke).mockReset()
})

function mountList() {
  const mount = document.createElement('div')
  mount.id = 'chatList'
  document.body.append(mount)
  return mount
}

function conversationAction(title: string, action: string) {
  fireEvent.click(screen.getByRole('button', { name: `Options for ${title}` }))
  return screen.getByRole('menuitem', { name: action })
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
    expect((requested.mock.calls[0][0] as CustomEvent).detail.conversation).toEqual({ id: 'new', title: 'Latest chat' })
  })

  it('rejects switching chats while a reply is working and keeps the active row selected', () => {
    const mount = mountList()
    const requested = vi.fn()
    const toast = document.createElement('div'); toast.id = 'toast'; document.body.append(toast)
    const toastShown = vi.fn()
    toast.addEventListener('tara:toast-show', toastShown)
    document.addEventListener('tara:conversation-row-open', requested)
    render(<ConversationList mount={mount} initialState={{ conversations: [
      { id: 'working', title: 'Current reply' }, { id: 'other', title: 'Other chat' },
    ], activeId: 'working', workingIds: ['working'] }} />)

    fireEvent.click(screen.getByRole('button', { name: 'Other chat' }))

    expect(requested).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Current reply' }).getAttribute('aria-current')).toBe('true')
    expect(screen.getByRole('button', { name: 'Other chat' }).hasAttribute('aria-current')).toBe(false)
    expect((toastShown.mock.calls[0][0] as CustomEvent<{ message: string }>).detail.message).toContain('Wait for the current reply')
  })

  it('marks an older history response stale when a newer chat load finishes first', async () => {
    const mount = mountList()
    const responses = new Map<string, (value: unknown) => void>()
    const fetch = vi.fn((input: RequestInfo | URL) => new Promise(resolve => {
      const id = new URL(String(input), 'http://tara.local').searchParams.get('conversation_id') || ''
      responses.set(id, resolve)
    }))
    vi.stubGlobal('fetch', fetch)
    stubWindowFetch(fetch as typeof window.fetch)
    render(<ConversationList mount={mount} />)

    const load = (id: string) => new Promise(resolve => {
      document.dispatchEvent(new CustomEvent('tara:conversation-history-load-request', { detail: { id, resolve } }))
    })
    const older = load('older')
    const newer = load('newer')
    await waitFor(() => expect(responses.size).toBe(2))
    responses.get('newer')!({ ok: true, json: async () => ({ messages: [{ user: 'new' }] }) })
    await expect(newer).resolves.toEqual({ messages: [{ user: 'new' }] })
    responses.get('older')!({ ok: true, json: async () => ({ messages: [{ user: 'old' }] }) })
    await expect(older).resolves.toEqual({ stale: true, messages: [] })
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

  it('loads persisted titles through typed Tauri IPC on mount before legacy bootstrap runs', async () => {
    const mount = mountList()
    Object.defineProperty(window, '__TAURI_INTERNALS__', { configurable: true, value: {} })
    vi.mocked(invoke).mockResolvedValue({ conversations: [{ id: 'saved', title: 'Persisted title', kind: 'chat' }] })
    const fetch = vi.fn()
    vi.stubGlobal('fetch', fetch)
    stubWindowFetch(fetch as typeof window.fetch)
    render(<ConversationList mount={mount} />)

    await waitFor(() => expect(invoke).toHaveBeenCalledWith('conversation_list'))
    expect(fetch).not.toHaveBeenCalled()
    expect(await screen.findByRole('button', { name: 'Persisted title' })).toBeTruthy()
  })

  it('loads selected conversation history through typed Tauri IPC in the packaged app', async () => {
    const mount = mountList()
    Object.defineProperty(window, '__TAURI_INTERNALS__', { configurable: true, value: {} })
    vi.mocked(invoke).mockResolvedValue({ conversations: [], messages: [{ id: 'episode', user: 'Hi', assistant: 'Hello' }] })
    const fetch = vi.fn()
    vi.stubGlobal('fetch', fetch)
    stubWindowFetch(fetch as typeof window.fetch)
    render(<ConversationList mount={mount} />)

    let loaded: unknown
    await act(async () => {
      document.dispatchEvent(new CustomEvent('tara:conversation-history-load-request', {
        detail: { id: '0123456789abcdef', resolve: (data: unknown) => { loaded = data } },
      }))
    })

    expect(invoke).toHaveBeenCalledWith('conversation_history', { conversationId: '0123456789abcdef' })
    expect(fetch).not.toHaveBeenCalled()
    expect(loaded).toEqual({ conversations: [], messages: [{ id: 'episode', user: 'Hi', assistant: 'Hello' }] })
  })

  it('requests a native approval with the chat title, removes the row after the API succeeds, and waits for refresh', async () => {
    const mount = mountList()
    const toast = document.createElement('div'); toast.id = 'toast'; document.body.append(toast)
    const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ temporary_artifacts_removed: 0 }) })
    vi.stubGlobal('fetch', fetch)
    stubWindowFetch(fetch as typeof window.fetch)
    render(<ConversationList mount={mount} initialState={{ conversations: [{ id: 'x', title: 'Remove me' }], activeId: '', workingIds: [] }} />)
    const onDeleted = (event: Event) => {
      const detail = (event as CustomEvent<{ refreshComplete: { resolve: () => void } }>).detail
      detail.refreshComplete.resolve()
    }
    document.addEventListener('tara:conversation-deleted', onDeleted)
    fireEvent.click(conversationAction('Remove me', 'Permanently delete'))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Remove me' })).toBeNull())
    expect(fetch).toHaveBeenCalledWith('/api/conversations/x', {
      method: 'DELETE', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title: 'Remove me' }),
    })
  })

  it('unlocks the delete action when native approval is cancelled so the user can retry', async () => {
    const mount = mountList()
    const toast = document.createElement('div'); toast.id = 'toast'; document.body.append(toast)
    const fetch = vi.fn()
      .mockRejectedValueOnce(new Error('cancelled'))
      .mockResolvedValueOnce({ ok: true, json: async () => ({ temporary_artifacts_removed: 0 }) })
    vi.stubGlobal('fetch', fetch)
    stubWindowFetch(fetch as typeof window.fetch)
    render(<ConversationList mount={mount} initialState={{ conversations: [{ id: 'retry', title: 'Retry delete' }], activeId: '', workingIds: [] }} />)
    const onDeleted = (event: Event) => (event as CustomEvent<{ refreshComplete: { resolve: () => void } }>).detail.refreshComplete.resolve()
    document.addEventListener('tara:conversation-deleted', onDeleted)

    fireEvent.click(conversationAction('Retry delete', 'Permanently delete'))
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1))
    await waitFor(() => expect((screen.getByRole('button', { name: 'Options for Retry delete' }) as HTMLButtonElement).disabled).toBe(false))
    fireEvent.click(conversationAction('Retry delete', 'Permanently delete'))
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Retry delete' })).toBeNull())
  })

  it('renames a row through the persisted API and handles an empty title safely', async () => {
    const mount = mountList()
    const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ conversation: { id: 'r', title: 'Renamed' } }) })
    vi.stubGlobal('fetch', fetch)
    stubWindowFetch(fetch as typeof window.fetch)
    render(<ConversationList mount={mount} initialState={{ conversations: [{ id: 'r', title: 'Original' }], activeId: '', workingIds: [] }} />)
    fireEvent.click(conversationAction('Original', 'Rename'))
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
    fireEvent.click(conversationAction('Copy source', 'Copy'))
    await waitFor(() => expect(fetch).toHaveBeenCalledWith('/api/clipboard', expect.objectContaining({ method: 'POST' })))
    expect(JSON.parse(String(fetch.mock.calls[1]?.[1]?.body))).toEqual({ text: 'You: Hi\n\nTara: Hello' })
  })
})
