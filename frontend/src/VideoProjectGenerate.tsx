import { useEffect, useState, type MouseEvent } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

export default function VideoProjectGenerate({ mount }: { mount: HTMLButtonElement }) {
  const initialJobId = mount.dataset.jobId || ''
  const duration = Number(mount.dataset.duration || 15)
  const projectStatus = mount.dataset.projectStatus || 'draft'
  const generationEnabled = mount.dataset.generationEnabled === 'true'
  const readyLabel = duration > 30 ? 'Edit to ≤30s to generate' : 'Generate video'
  const unavailableReason = !generationEnabled
    ? 'Review Local setup and accept both model terms to enable generation.'
    : duration > 30 ? 'This phase supports validation clips of up to 30 seconds.' : ''
  const initialLabel = projectStatus === 'generating' ? 'Generating…' : projectStatus === 'generated' ? 'Video generated' : readyLabel
  const [pending, setPending] = useState(Boolean(initialJobId))
  const [jobId, setJobId] = useState(initialJobId)
  const [label, setLabel] = useState(initialLabel)

  const setStatus = (text: string) => {
    const status = mount.closest('li')?.querySelector<HTMLElement>('[data-react-video-project-status="true"]')
    if (!status) return
    status.dataset.label = text
    dispatchBridgeEvent(status, 'tara:video-project-status-text', { text })
  }

  useEffect(() => {
    const started = (event: Event) => {
      const id = (event as CustomEvent<{ jobId?: string }>).detail?.jobId
      if (!id) return
      mount.dataset.jobId = id
      setPending(true)
      setJobId(id)
      const cancel = mount.parentElement?.querySelector<HTMLButtonElement>('[data-react-video-project-cancel="true"]')
      if (cancel) dispatchBridgeEvent(cancel, 'tara:video-cancel-state', { visible: true, jobId: id })
      setStatus('Starting local video generation…')
    }
    const finished = () => {
      mount.dataset.jobId = ''
      setJobId('')
      setPending(false)
      setLabel(readyLabel)
      const cancel = mount.parentElement?.querySelector<HTMLButtonElement>('[data-react-video-project-cancel="true"]')
      if (cancel) dispatchBridgeEvent(cancel, 'tara:video-generation-finished')
    }
    mount.addEventListener('tara:video-project-generation-started', started)
    mount.addEventListener('tara:video-generation-finished', finished)
    return () => {
      mount.removeEventListener('tara:video-project-generation-started', started)
      mount.removeEventListener('tara:video-generation-finished', finished)
    }
  }, [mount])

  useEffect(() => {
    if (!jobId) return
    let active = true
    let timer = 0
    const poll = async () => {
      let job: { status?: string; output_path?: string; progress?: string }
      try {
        const response = await fetch(`/api/video/jobs/${encodeURIComponent(jobId)}`, { cache: 'no-store' })
        job = await response.json()
        if (!response.ok) throw new Error('Video job status is unavailable.')
      } catch {
        if (active) {
          setStatus('Generation status unavailable. Retrying…')
          timer = window.setTimeout(() => void poll(), 1500)
        }
        return
      }
      if (!active) return
      setStatus(job.status === 'complete' ? `Video saved: ${job.output_path || ''}` : job.progress || 'Generating video locally…')
      if (job.status === 'complete' || job.status === 'failed' || job.status === 'cancelled') {
        if (job.status === 'complete' || job.status === 'cancelled') {
          const message = job.status === 'complete' ? `Video generated: ${job.output_path || ''}` : job.progress || 'Video generation cancelled; the draft is still saved.'
          const feedback = mount.ownerDocument.getElementById('videoSaveFeedback')
          if (feedback) dispatchBridgeEvent(feedback, 'tara:video-feedback-state', { message, state: 'success' })
          dispatchBridgeEvent(mount.ownerDocument, 'tara:video-projects-refresh-request')
        }
        dispatchBridgeEvent(mount, 'tara:video-generation-finished')
        return
      }
      timer = window.setTimeout(() => void poll(), 1500)
    }
    void poll()
    return () => { active = false; window.clearTimeout(timer) }
  }, [mount, jobId])

  useEffect(() => {
    mount.disabled = pending || !generationEnabled || projectStatus !== 'draft' || duration > 30
    mount.title = unavailableReason
  }, [mount, pending, generationEnabled, projectStatus, duration, unavailableReason])

  const generate = async (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault()
    event.stopPropagation()
    if (pending || !generationEnabled || projectStatus !== 'draft' || duration > 30) return
    setPending(true)
    setLabel('Generating…')
    try {
      const response = await fetch('/api/video/generate', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project_id: mount.dataset.projectId }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Generation could not start.')
      dispatchBridgeEvent(mount, 'tara:video-project-generation-started', { jobId: result.job_id })
    } catch (error) {
      setPending(false)
      setLabel(readyLabel)
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: error instanceof Error ? error.message : String(error) })
    }
  }

  return <span onClick={generate}>{label}</span>
}
