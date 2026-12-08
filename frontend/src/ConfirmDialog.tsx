import { useEffect, useRef, useState } from 'react'

type DialogRequest = {
  id: number
  kind: 'confirm' | 'unsaved-project' | 'conversation-conflict'
  message?: string
  detail?: string
  existingTitle?: string
}

function confirmLogo(conflict: boolean) {
  if (conflict) return <svg viewBox="0 0 512 512" aria-hidden="true" className="tara-confirm-logo"><image href="/tara-logo.png" width="512" height="512" preserveAspectRatio="xMidYMid meet" /></svg>
  return <svg viewBox="0 0 512 512" aria-hidden="true" className="tara-confirm-logo">
    <defs><linearGradient id="taraConfirmGradient" x1="0" y1="0" x2="1" y2="1"><stop stopColor="#60a5fa" /><stop offset="1" stopColor="#2563eb" /></linearGradient></defs>
    <rect x="20" y="20" width="472" height="472" rx="116" fill="url(#taraConfirmGradient)" />
    <path d="M256 92l28 102 102 28-102 28-28 102-28-102-102-28 102-28z" fill="white" />
    <circle cx="380" cy="132" r="20" fill="white" />
  </svg>
}

export default function ConfirmDialog({ mount }: { mount: HTMLElement }) {
  const [request, setRequest] = useState<DialogRequest | null>(null)
  const dialogRef = useRef<HTMLDialogElement>(null)
  const primaryActionRef = useRef<HTMLButtonElement>(null)
  const cancelRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    const open = (event: Event) => {
      const detail = (event as CustomEvent<DialogRequest>).detail
      if (detail) setRequest(detail)
    }
    mount.addEventListener('tara:confirm-dialog-open', open)
    return () => mount.removeEventListener('tara:confirm-dialog-open', open)
  }, [mount])

  useEffect(() => {
    const dialog = dialogRef.current
    if (!request || !dialog) return
    if (!dialog.open) dialog.showModal()
    if (request.kind === 'unsaved-project') cancelRef.current?.focus()
    else primaryActionRef.current?.focus()
  }, [request])

  const finish = (value: boolean | string) => {
    if (!request) return
    dialogRef.current?.close()
    const EventInFrame = mount.ownerDocument.defaultView?.CustomEvent
    if (EventInFrame) mount.dispatchEvent(new EventInFrame('tara:confirm-dialog-result', { detail: { id: request.id, value } }))
    setRequest(null)
  }

  const message = request?.kind === 'unsaved-project'
    ? 'Unsaved project work in progress.'
    : request?.kind === 'conversation-conflict'
      ? `A conversation named “${request.existingTitle || ''}” already exists. Would you like to merge them or choose a different title?`
      : request?.message || ''

  return <dialog ref={dialogRef} className="tara-confirm-dialog" onCancel={(event) => {
    event.preventDefault()
    finish(request?.kind === 'confirm' ? false : 'cancel')
  }}>
    {request && <>
      <div className="tara-confirm-question-row">
        {confirmLogo(request.kind === 'conversation-conflict')}
        <div className="tara-confirm-question">
          {message}
          {request.kind === 'unsaved-project' && <span className="tara-confirm-detail">Your changes have not been saved as a project. Still want to create another video project?</span>}
          {request.kind === 'confirm' && request.detail && <span className="tara-confirm-detail">{request.detail}</span>}
        </div>
      </div>
      <div className="tara-confirm-actions">
        <button ref={cancelRef} type="button" onClick={() => finish(request.kind === 'confirm' ? false : 'cancel')}>Cancel</button>
        {request.kind === 'unsaved-project' && <button type="button" className="confirm-discard" onClick={() => finish('discard')}>Discard Project</button>}
        {request.kind === 'conversation-conflict' && <button type="button" onClick={() => finish('rename')}>Choose another title</button>}
        <button ref={primaryActionRef} type="button" className="confirm-yes" onClick={() => finish(request.kind === 'confirm' ? true : request.kind === 'unsaved-project' ? 'continue' : 'merge')}>
          {request.kind === 'conversation-conflict' ? 'Merge conversations' : 'Continue'}
        </button>
      </div>
    </>}
  </dialog>
}
