import { useEffect, useRef, useState } from 'react'

type PasswordRequest = { id: number; action: string }

export default function AdminPasswordDialog({ mount }: { mount: HTMLElement }) {
  const [request, setRequest] = useState<PasswordRequest | null>(null)
  const dialogRef = useRef<HTMLDialogElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const open = (event: Event) => {
      const detail = (event as CustomEvent<PasswordRequest>).detail
      if (detail) setRequest(detail)
    }
    mount.addEventListener('tara:admin-password-open', open)
    return () => mount.removeEventListener('tara:admin-password-open', open)
  }, [mount])

  useEffect(() => {
    if (!request || !dialogRef.current) return
    if (!dialogRef.current.open) dialogRef.current.showModal()
    inputRef.current?.focus()
  }, [request])

  const finish = (value: string | null) => {
    if (!request) return
    dialogRef.current?.close()
    const EventInFrame = mount.ownerDocument.defaultView?.CustomEvent
    if (EventInFrame) mount.dispatchEvent(new EventInFrame('tara:admin-password-result', { detail: { id: request.id, value } }))
    setRequest(null)
  }

  return <dialog ref={dialogRef} className="memory-dialog" onCancel={(event) => {
    event.preventDefault()
    finish(null)
  }}>
    {request && <>
      <div className="memory-head"><strong>{request.action}</strong></div>
      <div className="memory-body">
        <form onSubmit={(event) => {
          event.preventDefault()
          const password = inputRef.current?.value || ''
          if (!password) { inputRef.current?.focus(); return }
          finish(password)
        }}>
          <label>Admin password<input ref={inputRef} type="password" autoComplete="current-password" required style={{ width: '100%', margin: '8px 0 14px' }} /></label>
          <div className="tara-confirm-actions"><button type="button" onClick={() => finish(null)}>Cancel</button><button type="submit" className="confirm-yes">Confirm</button></div>
        </form>
      </div>
    </>}
  </dialog>
}
