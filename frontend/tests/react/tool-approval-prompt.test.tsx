import { describe, expect, it } from 'vitest'
import { hasNativeRequestBroker, requestConfirmation } from '../../src/confirmRequest'

// The in-page ToolApprovalPrompt component was removed deliberately: in the
// desktop app Rust displays the one authoritative approval prompt for
// protected requests (see confirmRequest.ts), so there is no React prompt to
// render or answer. What remains frontend-owned, and is covered here, is the
// broker detection and the confirm-dialog fallback contract.
describe('tool authorization prompt ownership', () => {
  it('reports no native broker outside the Tauri runtime', () => {
    expect(hasNativeRequestBroker(document)).toBe(false)
  })

  it('resolves confirmations to false when no confirm dialog is mounted', async () => {
    document.body.replaceChildren()
    await expect(requestConfirmation(document, 'Allow Tara to delete this conversation?')).resolves.toBe(false)
  })

  it('round-trips a confirmation through the mounted confirm dialog', async () => {
    const mount = document.createElement('div')
    mount.id = 'confirmDialogMount'
    document.body.append(mount)
    mount.addEventListener('tara:confirm-dialog-open', event => {
      const detail = (event as CustomEvent<{ id: number; message: string }>).detail
      expect(detail.message).toBe('Allow Tara to delete this conversation?')
      mount.dispatchEvent(new CustomEvent('tara:confirm-dialog-result', { detail: { id: detail.id, value: true } }))
    })
    await expect(requestConfirmation(document, 'Allow Tara to delete this conversation?')).resolves.toBe(true)
    document.body.replaceChildren()
  })
})
