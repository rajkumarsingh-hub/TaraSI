import { dispatchBridgeEvent } from './bridgeEvent'

let passwordSequence = 3_000_000_000
let textSequence = 4_000_000_000

export function requestAdminPassword(document: Document, action: string): Promise<string | null> {
  const mount = document.getElementById('adminPasswordDialogMount')
  if (!mount) return Promise.reject(new Error('The admin password dialog is unavailable.'))
  const id = ++passwordSequence
  return new Promise((resolve) => {
    const onResult = (event: Event) => {
      const result = (event as CustomEvent<{ id?: number; value?: string | null }>).detail
      if (result?.id !== id) return
      mount.removeEventListener('tara:admin-password-result', onResult)
      resolve(typeof result.value === 'string' ? result.value : null)
    }
    mount.addEventListener('tara:admin-password-result', onResult)
    dispatchBridgeEvent(mount, 'tara:admin-password-open', { id, action })
  })
}

export function requestTextInput(document: Document, message: string, initialValue = ''): Promise<string | null> {
  const mount = document.getElementById('textPromptDialogMount')
  if (!mount) return Promise.reject(new Error('The text input dialog is unavailable.'))
  const id = ++textSequence
  return new Promise((resolve) => {
    const onResult = (event: Event) => {
      const result = (event as CustomEvent<{ id?: number; value?: string | null }>).detail
      if (result?.id !== id) return
      mount.removeEventListener('tara:text-prompt-result', onResult)
      resolve(typeof result.value === 'string' ? result.value : null)
    }
    mount.addEventListener('tara:text-prompt-result', onResult)
    dispatchBridgeEvent(mount, 'tara:text-prompt-open', { id, message, initialValue })
  })
}
