import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

export default function VideoProjectCancel({ mount }: { mount: HTMLButtonElement }) {
  const [jobId, setJobId] = useState(mount.dataset.jobId || '')
  const [pending, setPending] = useState(false)
  const setStatus = (text: string) => {
    const status = mount.closest('li')?.querySelector<HTMLElement>('[data-react-video-project-status="true"]')
    if (!status) return
    status.dataset.label = text
    status.dispatchEvent(new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)('tara:video-project-status-text'))
  }

  useEffect(() => {
    mount.hidden = mount.dataset.projectStatus !== 'generating' || !mount.dataset.jobId
    const update = (event: Event) => {
      const detail = (event as CustomEvent<{ jobId?: string; visible?: boolean }>).detail
      if (!detail) return
      setJobId(detail.jobId || '')
      if (typeof detail.visible === 'boolean') mount.hidden = !detail.visible
      if (!detail.visible) setPending(false)
    }
    mount.addEventListener('tara:video-cancel-state', update)
    const finished = () => { setPending(false); setJobId(''); mount.hidden = true }
    mount.addEventListener('tara:video-generation-finished', finished)
    return () => {
      mount.removeEventListener('tara:video-cancel-state', update)
      mount.removeEventListener('tara:video-generation-finished', finished)
    }
  }, [mount])

  useEffect(() => {
    mount.disabled = pending || !jobId
  }, [mount, pending, jobId])

  const cancel = async () => {
    if (!jobId || pending) return
    setPending(true)
    try {
      const response = await fetch('/api/video/jobs/' + encodeURIComponent(jobId) + '/cancel', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not cancel generation.')
      setStatus('Cancellation requested. Tara is stopping the local process…')
      const generate = mount.parentElement?.querySelector<HTMLButtonElement>('[data-react-video-project-generate="true"]')
      if (generate) dispatchBridgeEvent(generate, 'tara:video-cancel-requested')
    } catch (error) {
      setPending(false)
      setStatus('Could not cancel generation. ' + (error instanceof Error ? error.message : String(error)))
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: error instanceof Error ? error.message : String(error) })
    }
  }

  return <span onClick={() => void cancel()}>{pending ? 'Cancelling…' : 'Cancel generation'}</span>
}
