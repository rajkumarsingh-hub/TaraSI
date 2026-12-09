import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import MemoryComposer from '../../src/MemoryComposer'
import MemoryRecords, { type MemoryData } from '../../src/MemoryRecords'

afterEach(() => {
  cleanup()
  document.body.replaceChildren()
})

describe('React memory settings', () => {
  it('submits a trimmed fact and clears the composer only after success', async () => {
    const mount = document.createElement('div')
    document.body.append(mount)
    const request = vi.fn()
    mount.addEventListener('tara:memory-add', request)
    render(<MemoryComposer mount={mount} />)

    const input = screen.getByRole('textbox', { name: 'A fact Tara should remember' })
    fireEvent.change(input, { target: { value: '  Tara likes jasmine tea.  ' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect(request).toHaveBeenCalledOnce()
    expect((request.mock.calls[0][0] as CustomEvent).detail).toEqual({ fact: 'Tara likes jasmine tea.' })
    expect((screen.getByRole('button', { name: 'Saving…' }) as HTMLButtonElement).disabled).toBe(true)

    act(() => mount.dispatchEvent(new CustomEvent('tara:memory-add-result', { detail: { ok: false, message: 'Storage is locked.' } })))
    expect((input as HTMLInputElement).value).toBe('  Tara likes jasmine tea.  ')
    expect(screen.getByRole('status').textContent).toContain('Storage is locked.')
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    act(() => mount.dispatchEvent(new CustomEvent('tara:memory-add-result', { detail: { ok: true, message: 'Fact saved.' } })))
    await waitFor(() => expect((input as HTMLInputElement).value).toBe(''))
    expect(screen.getByRole('status').textContent).toContain('Fact saved.')
  })

  it('edits and deletes saved facts through the host event bridge and refreshes state', async () => {
    const mount = document.createElement('div')
    document.body.append(mount)
    const initial: MemoryData = { facts: [{ id: 9, text: 'Old fact' }], recent_actions: [] }
    const requests: CustomEvent[] = []
    mount.addEventListener('tara:memory-record-action', event => requests.push(event as CustomEvent))
    render(<MemoryRecords mount={mount} initialData={initial} />)

    fireEvent.click(screen.getByRole('button', { name: 'Edit remembered fact' }))
    fireEvent.change(screen.getByRole('textbox', { name: 'Edit remembered fact' }), { target: { value: 'Updated fact' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect(requests.at(-1)?.detail).toEqual({ action: 'edit', id: 9, fact: 'Updated fact' })
    act(() => {
      mount.dispatchEvent(new CustomEvent('tara:memory-record-action-result', { detail: { action: 'edit', id: 9, ok: true, message: 'Saved.' } }))
      mount.dispatchEvent(new CustomEvent('tara:memory-records-state', { detail: { facts: [{ id: 9, text: 'Updated fact' }], recent_actions: [] } }))
    })
    expect(await screen.findByText('Updated fact')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Delete remembered fact' }))
    expect(requests.at(-1)?.detail).toEqual({ action: 'delete-fact', id: 9 })
    act(() => mount.dispatchEvent(new CustomEvent('tara:memory-record-action-result', { detail: { action: 'delete-fact', id: 9, ok: false, message: 'Deletion failed.' } })))
    expect(screen.getByRole('status').textContent).toContain('Deletion failed.')
    expect((screen.getByRole('button', { name: 'Delete remembered fact' }) as HTMLButtonElement).disabled).toBe(false)
  })

  it('exports facts and recent actions, and refreshes recent-action records', async () => {
    const mount = document.createElement('div')
    document.body.append(mount)
    const initial: MemoryData = {
      facts: [{ id: 'f1', text: 'Likes jasmine tea' }],
      recent_actions: [{ id: 7, request: 'Find tea shops', actions: [{ tool: 'web_search', result: '3 results' }] }],
    }
    const requests: CustomEvent[] = []
    mount.addEventListener('tara:memory-record-action', event => requests.push(event as CustomEvent))
    render(<MemoryRecords mount={mount} initialData={initial} />)
    fireEvent.click(screen.getByRole('button', { name: 'Export saved facts' }))
    expect(requests.at(-1)?.detail).toEqual({ action: 'export', section: 'facts' })
    fireEvent.click(screen.getByRole('button', { name: 'Export recent actions' }))
    expect(requests.at(-1)?.detail).toEqual({ action: 'export', section: 'recent_actions' })
    fireEvent.click(screen.getByRole('button', { name: 'Delete recent action' }))
    expect(requests.at(-1)?.detail).toEqual({ action: 'delete-action', id: 7 })
    act(() => mount.dispatchEvent(new CustomEvent('tara:memory-records-state', { detail: { facts: [], recent_actions: [] } })))
    expect(await screen.findByText('No saved facts yet.')).toBeTruthy()
    expect(await screen.findByText('No recent actions saved.')).toBeTruthy()
  })
})
