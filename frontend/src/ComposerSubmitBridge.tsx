import { useEffect } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

export default function ComposerSubmitBridge({ mount, eventName = 'tara:composer-submit-request' }: { mount: HTMLElement; eventName?: string }) {
  useEffect(() => {
    const form = mount.closest('form')
    if (!form) return
    const submit = (event: Event) => {
      event.preventDefault()
      const doc = mount.ownerDocument
      const attachmentInput = doc.getElementById('attachmentInput') as HTMLInputElement | null
      if (form.dataset.busy === 'true' && Number(attachmentInput?.dataset.attachmentCount || 0) > 0) {
        const message = form.dataset.turnStarting === 'true'
          ? 'Wait for Tara’s reply to start before sending attachments.'
          : 'Wait for the current reply to finish before sending attachments.'
        dispatchBridgeEvent(doc.getElementById('toast') || mount, 'tara:toast-show', { message })
        return
      }
      const input = doc.getElementById('messageInput') as HTMLTextAreaElement | null
      const text = input?.value || ''
      if (input) { input.value = ''; input.style.height = 'auto' }
      dispatchBridgeEvent(form, eventName, { text })
    }
    form.addEventListener('submit', submit)
    return () => form.removeEventListener('submit', submit)
  }, [mount, eventName])
  return null
}
