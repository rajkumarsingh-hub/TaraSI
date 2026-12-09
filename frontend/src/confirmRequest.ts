import { dispatchBridgeEvent } from './bridgeEvent'
import { isTauriRuntime } from './isTauriRuntime'

let sequence = 2_000_000_000

/** In the desktop app, Rust displays the one authoritative approval prompt for protected requests. */
export function hasNativeRequestBroker(document: Document): boolean {
  return isTauriRuntime(document.defaultView)
}

export function requestConfirmation(document: Document, message: string, detail = ''): Promise<boolean> {
  const mount = document.getElementById('confirmDialogMount')
  if (!mount) return Promise.resolve(false)
  const id = ++sequence
  return new Promise((resolve) => {
    const onResult = (event: Event) => {
      const result = (event as CustomEvent<{ id?: number; value?: unknown }>).detail
      if (result?.id !== id) return
      mount.removeEventListener('tara:confirm-dialog-result', onResult)
      resolve(result.value === true)
    }
    mount.addEventListener('tara:confirm-dialog-result', onResult)
    dispatchBridgeEvent(mount, 'tara:confirm-dialog-open', { id, kind: 'confirm', message, detail })
  })
}
