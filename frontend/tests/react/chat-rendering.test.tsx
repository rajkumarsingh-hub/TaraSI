import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import AssistantReply from '../../src/AssistantReply'
import MessageWorkProgress from '../../src/MessageWorkProgress'

afterEach(() => { cleanup(); document.body.replaceChildren() })

describe('React chat reply rendering', () => {
  it('shows final reply text with safe emphasis and links', () => {
    const mount = document.createElement('div')
    render(<AssistantReply mount={mount} />)
    act(() => mount.dispatchEvent(new CustomEvent('tara:assistant-reply-final', { detail: { text: 'Here is **the answer**: [source](https://example.com)' } })))
    expect(screen.getByText('the answer').tagName).toBe('STRONG')
    const link = screen.getByRole('link', { name: 'source' })
    expect(link.getAttribute('href')).toBe('https://example.com')
    expect(link.getAttribute('rel')).toBe('noopener noreferrer')
  })

  it('replaces streamed placeholder text with the completed response', () => {
    const mount = document.createElement('div')
    render(<AssistantReply mount={mount} />)
    act(() => mount.dispatchEvent(new CustomEvent('tara:assistant-reply-stream', { detail: { text: '*Tara is getting started…*' } })))
    expect(screen.getByText('*Tara is getting started…*')).toBeTruthy()
    act(() => mount.dispatchEvent(new CustomEvent('tara:assistant-reply-final', { detail: { text: 'The final result is ready.' } })))
    expect(screen.getByText('The final result is ready.')).toBeTruthy()
  })
})

describe('React saved work progress', () => {
  it('renders recorded history actions and does not invent a starting status', () => {
    const mount = document.createElement('div')
    mount.dataset.historyActions = JSON.stringify([{ tool: 'web_search', provider: 'Local search', query: 'weather', result: 'Sunny' }])
    render(<MessageWorkProgress mount={mount} initialState={{ items: [], status: 'Tara is getting started…' }} />)
    expect(screen.getByText(/Search: Local search/)).toBeTruthy()
    expect(screen.getByText('Result summary: Sunny')).toBeTruthy()
    expect(screen.queryByText('Tara is getting started…')).toBeNull()
    expect(screen.getByRole('status').textContent).toBe('Completed actions')
  })

  it('states when a saved turn has no recorded actions', () => {
    const mount = document.createElement('div')
    mount.dataset.historyActions = '[]'
    render(<MessageWorkProgress mount={mount} initialState={{ items: [], status: 'Tara is getting started…' }} />)
    expect(screen.getByRole('status').textContent).toBe('No actions recorded')
  })

  it('adds safe tool summaries and honors controller state updates', () => {
    const mount = document.createElement('div')
    render(<MessageWorkProgress mount={mount} initialState={{ items: [], status: 'Waiting' }} />)
    act(() => mount.dispatchEvent(new CustomEvent('tara:message-work-tool-event', { detail: { type: 'tool_skipped', reason: 'Search skipped; no request was sent.' } })))
    expect(screen.getByText('Search skipped; no request was sent.')).toBeTruthy()
    act(() => mount.dispatchEvent(new CustomEvent('tara:message-work-state', { detail: { items: ['Checked the local file'], status: 'Done' } })))
    expect(screen.getByText('Checked the local file')).toBeTruthy()
    expect(screen.getByRole('status').textContent).toBe('Done')
    fireEvent.click(screen.getByText('Tara’s progress & summary'))
  })
})
