import { useEffect, useRef, useState } from 'react'

type PromptRequest = { id: number; message: string; initialValue: string }

export default function TextPromptDialog({ mount }: { mount: HTMLElement }) {
  const [request, setRequest] = useState<PromptRequest | null>(null)
  const dialogRef = useRef<HTMLDialogElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const open = (event: Event) => {
      const detail = (event as CustomEvent<PromptRequest>).detail
      if (detail) setRequest(detail)
    }
    mount.addEventListener('tara:text-prompt-open', open)
    return () => mount.removeEventListener('tara:text-prompt-open', open)
  }, [mount])

  useEffect(() => {
    if (!request || !dialogRef.current) return
    if (!dialogRef.current.open) dialogRef.current.showModal()
    inputRef.current?.focus()
    inputRef.current?.select()
  }, [request])

  const finish = (value: string | null) => {
    if (!request) return
    dialogRef.current?.close()
    const EventInFrame = mount.ownerDocument.defaultView?.CustomEvent
    if (EventInFrame) mount.dispatchEvent(new EventInFrame('tara:text-prompt-result', { detail: { id: request.id, value } }))
    setRequest(null)
  }

  return <dialog ref={dialogRef} className="memory-dialog" aria-labelledby="textPromptHeading" onCancel={(event) => {
    event.preventDefault()
    finish(null)
  }}>
    {request && <>
      <div className="memory-head"><strong id="textPromptHeading">{request.message}</strong><button type="button" className="memory-close" onClick={() => finish(null)}>Cancel</button></div>
      <div className="memory-body"><form onSubmit={(event) => { event.preventDefault(); finish(inputRef.current?.value ?? '') }}>
        <input ref={inputRef} type="text" aria-label={request.message} defaultValue={request.initialValue} style={{ width: '100%', margin: '8px 0 14px' }} />
        <div className="tara-confirm-actions"><button type="submit" className="confirm-yes">Continue</button></div>
      </form></div>
    </>}
  </dialog>
}
