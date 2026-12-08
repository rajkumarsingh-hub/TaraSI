import { useEffect, useState } from 'react'

type DeleteResult = { ok: boolean; error?: string }

export default function VideoProjectDeleteConfirmation({ mount, title, generated, projectId }: {
  mount: HTMLElement
  title: string
  generated: boolean
  projectId: string
}) {
  const [open, setOpen] = useState(false)
  const [deleteMedia, setDeleteMedia] = useState(false)
  const [pending, setPending] = useState(false)
  const [status, setStatus] = useState('')
  useEffect(() => {
    const show = () => { setDeleteMedia(false); setStatus(''); setOpen(true) }
    const result = (event: Event) => {
      const { ok, error } = (event as CustomEvent<DeleteResult>).detail || { ok: false }
      setPending(false)
      if (error) setStatus(`Project was not deleted. ${error}`)
      if (ok) { setOpen(false); setDeleteMedia(false) }
    }
    mount.addEventListener('tara:video-project-delete-open', show)
    mount.addEventListener('tara:video-project-delete-result', result)
    return () => {
      mount.removeEventListener('tara:video-project-delete-open', show)
      mount.removeEventListener('tara:video-project-delete-result', result)
    }
  }, [mount])
  useEffect(() => { mount.hidden = !open }, [mount, open])
  const emitConfirm = async () => {
    if (pending) return
    setPending(true)
    setStatus('Deleting project…')
    const EventConstructor = mount.ownerDocument.defaultView?.CustomEvent || CustomEvent
    try {
      const response = await fetch(`/api/video/projects/${encodeURIComponent(projectId)}`, { method: 'DELETE', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ delete_media_files: deleteMedia }) })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not delete this project.')
      setStatus('')
      mount.dispatchEvent(new EventConstructor('tara:video-project-delete-result', { detail: { ok: true } }))
      mount.ownerDocument.dispatchEvent(new EventConstructor('tara:video-project-deleted', { detail: { id: projectId, title, generated, deletedMediaFiles: result.deleted_media_files || [], keptMediaFiles: (result.kept_media_files || []).length + (result.failed_media_files || []).length } }))
    } catch (cause) {
      const error = cause instanceof Error ? cause.message : String(cause)
      setStatus(`Project was not deleted. ${error}`)
      mount.dispatchEvent(new EventConstructor('tara:video-project-delete-result', { detail: { ok: false, error } }))
    }
  }
  return <>
    <strong>Delete the saved {generated ? 'project' : 'draft'} “{title}”?</strong>
    <label>
      <input type="checkbox" checked={deleteMedia} onChange={(event) => setDeleteMedia(event.target.checked)} />
      <span>Also delete associated media files listed in this project</span>
    </label>
    <button type="button" className="video-project-delete-cancel" disabled={pending} onClick={() => { setOpen(false); setDeleteMedia(false); mount.dispatchEvent(new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)('tara:video-project-delete-cancel')) }}>Cancel</button>
    <button type="button" className="video-project-delete-confirm-button" disabled={pending} onClick={emitConfirm}>{generated ? 'Delete project' : 'Delete draft'}</button>
    <small role="status" aria-live="polite">{status}</small>
  </>
}
