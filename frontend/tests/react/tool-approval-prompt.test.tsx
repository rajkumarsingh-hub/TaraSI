import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ToolApprovalPrompt from '../../src/ToolApprovalPrompt'

afterEach(() => {
  cleanup()
  document.body.replaceChildren()
  vi.unstubAllGlobals()
})

function requestPermission(host: HTMLElement, answer: (decision: 'once' | 'always' | 'reenable' | 'cancel') => Promise<void>) {
  document.dispatchEvent(new CustomEvent('tara:tool-approval-request', {
    detail: { host, question: 'Allow Tara to delete this conversation?', alwaysLabel: '', alwaysDecision: 'always', allowAlways: false, answer },
  }))
}

describe('tool authorization prompt', () => {
  it('reveals the hidden authorization host and sends Allow once to the broker', async () => {
    const host = document.createElement('div')
    host.id = 'toolApprovalPromptMount'
    host.hidden = true
    const root = document.createElement('div')
    document.body.append(host, root)
    const answer = vi.fn().mockResolvedValue(undefined)
    render(<ToolApprovalPrompt mount={host} />, { container: root })

    await act(async () => requestPermission(host, answer))

    expect(host.hidden).toBe(false)
    expect(screen.getByRole('group', { name: 'Tool permission request' }).textContent).toContain('delete this conversation')
    fireEvent.click(screen.getByRole('button', { name: 'Allow once' }))
    await waitFor(() => expect(answer).toHaveBeenCalledWith('once'))
    await waitFor(() => expect(host.hidden).toBe(true))
  })

  it('cancels a pending authorization and hides its host', async () => {
    const host = document.createElement('div')
    host.hidden = true
    const root = document.createElement('div')
    document.body.append(host, root)
    const answer = vi.fn().mockResolvedValue(undefined)
    render(<ToolApprovalPrompt mount={host} />, { container: root })

    await act(async () => requestPermission(host, answer))
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))

    await waitFor(() => expect(answer).toHaveBeenCalledWith('cancel'))
    await waitFor(() => expect(host.hidden).toBe(true))
  })
})
