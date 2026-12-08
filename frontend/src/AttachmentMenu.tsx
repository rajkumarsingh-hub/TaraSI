import { useEffect, useRef, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type Props = { fileInput: HTMLInputElement }

export default function AttachmentMenu({ fileInput }: Props) {
  const [open, setOpen] = useState(false)
  const wrapperRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const filesOptionRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    const ownerDocument = fileInput.ownerDocument
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target
      if (target instanceof ownerDocument.defaultView!.Node
        && !wrapperRef.current?.contains(target)) setOpen(false)
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && open) {
        setOpen(false)
        triggerRef.current?.focus()
      }
    }
    ownerDocument.addEventListener('pointerdown', onPointerDown)
    ownerDocument.addEventListener('keydown', onKeyDown)
    return () => {
      ownerDocument.removeEventListener('pointerdown', onPointerDown)
      ownerDocument.removeEventListener('keydown', onKeyDown)
    }
  }, [fileInput, open])

  useEffect(() => {
    const validateFiles = () => {
      const incoming = Array.from(fileInput.files || [])
      fileInput.value = ''
      let count = Number(fileInput.dataset.attachmentCount || 0)
      let total = Number(fileInput.dataset.attachmentBytes || 0)
      const accepted: File[] = []
      for (const file of incoming) {
        if (count >= 8) { dispatchBridgeEvent(fileInput.ownerDocument.getElementById('toast') || fileInput, 'tara:toast-show', { message: 'Attach no more than 8 files at a time.' }); break }
        if (!file.size) { dispatchBridgeEvent(fileInput.ownerDocument.getElementById('toast') || fileInput, 'tara:toast-show', { message: `${file.name} is empty.` }); continue }
        if (file.size > 8 * 1024 * 1024) { dispatchBridgeEvent(fileInput.ownerDocument.getElementById('toast') || fileInput, 'tara:toast-show', { message: `${file.name} is larger than the 8 MB per-file limit.` }); continue }
        if (total + file.size > 14 * 1024 * 1024) { dispatchBridgeEvent(fileInput.ownerDocument.getElementById('toast') || fileInput, 'tara:toast-show', { message: 'Attachments together must be no larger than 14 MB.' }); break }
        accepted.push(file)
        count += 1
        total += file.size
      }
      if (accepted.length) dispatchBridgeEvent(fileInput, 'tara:attachments-validated', { files: accepted })
    }
    fileInput.addEventListener('change', validateFiles)
    return () => fileInput.removeEventListener('change', validateFiles)
  }, [fileInput])

  useEffect(() => {
    if (open) filesOptionRef.current?.focus()
  }, [open])

  return (
    <div className="attachment-menu-wrap" ref={wrapperRef}>
      <button
        className="icon-button"
        id="attachmentButton"
        type="button"
        title="Attach"
        aria-label="Attach"
        aria-haspopup="menu"
        aria-expanded={open}
        ref={triggerRef}
        onClick={() => setOpen((value) => !value)}
      >
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="m21.4 11.1-8.9 8.9a6 6 0 0 1-8.5-8.5l9.2-9.2a4 4 0 0 1 5.7 5.7l-9.2 9.2a2 2 0 0 1-2.8-2.8l8.5-8.5" />
        </svg>
      </button>
      <div className="attachment-menu" id="attachmentMenu" role="menu" hidden={!open}>
        <button
          className="attachment-menu-item"
          id="attachFilesOption"
          type="button"
          role="menuitem"
          ref={filesOptionRef}
          onClick={() => {
            setOpen(false)
            fileInput.click()
          }}
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
            <path d="M14 2v6h6M8 13h8M8 17h8" />
          </svg>
          <span>Files</span>
        </button>
      </div>
    </div>
  )
}
