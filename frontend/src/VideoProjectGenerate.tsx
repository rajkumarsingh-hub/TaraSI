import { useCallback, useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { dispatchBridgeEvent } from './bridgeEvent'
import type { VideoPipelineStep } from './VideoGenerationPipeline'

// Single-owner pipeline rule: the full snakeline belongs to the screen that
// owns the job (New Video "Video" phase / character profile). A saved-project
// list row only ever shows this compact one-line status, never a second
// VideoGenerationPipeline panel.
type CompactStatus = { message: string; percent: number | null }

function compactStatus(job: {
  status?: string
  progress?: string
  current_operation?: string
  progress_percent?: number
  pipeline_steps?: VideoPipelineStep[]
}): CompactStatus {
  const steps = Array.isArray(job.pipeline_steps) ? job.pipeline_steps : []
  const stage = steps.find(step => ['active', 'failed', 'cancelled'].includes(step.status))?.label
  const message = job.progress || job.current_operation || 'Generating video locally…'
  const percent = job.status === 'complete'
    ? 100
    : Number.isFinite(job.progress_percent) ? Math.max(0, Math.min(100, Math.round(Number(job.progress_percent)))) : null
  return { message: stage && !message.includes(stage) ? `${stage}: ${message}` : message, percent }
}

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
  const [status, setCompactStatus] = useState<CompactStatus | null>(null)

  const setStatus = useCallback((text: string) => {
    const statusElement = mount.closest('li')?.querySelector<HTMLElement>('[data-react-video-project-status="true"]')
    if (!statusElement) return
    statusElement.dataset.label = text
    dispatchBridgeEvent(statusElement, 'tara:video-project-status-text', { text })
  }, [mount])

  useEffect(() => {
    const started = (event: Event) => {
      const id = (event as CustomEvent<{ jobId?: string }>).detail?.jobId
      if (!id) return
      mount.dataset.jobId = id
      setPending(true)
      setJobId(id)
      setCompactStatus({ message: 'Queued local video generation…', percent: 2 })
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
  }, [mount, readyLabel, setStatus])

  useEffect(() => {
    if (!jobId) return
    let active = true
    let timer = 0
    const poll = async () => {
      let job: { status?: string; output_path?: string; progress?: string; current_operation?: string; progress_percent?: number; pipeline_steps?: VideoPipelineStep[] }
      try {
        const response = await fetch(`/api/video/jobs/${encodeURIComponent(jobId)}`, { cache: 'no-store' })
        job = await response.json()
        if (!response.ok) throw new Error('Video job status is unavailable.')
      } catch {
        if (active) {
          setStatus('Generation status unavailable. Retrying…')
          timer = window.setTimeout(() => void poll(), 750)
        }
        return
      }
      if (!active) return
      setCompactStatus(compactStatus(job))
      setStatus(job.status === 'complete' ? `Video saved: ${job.output_path || ''}` : job.progress || 'Generating video locally…')
      if (job.status === 'complete' || job.status === 'failed' || job.status === 'cancelled') {
        if (job.status === 'complete') setCompactStatus({ message: job.progress || 'Video generated.', percent: 100 })
        window.setTimeout(() => setCompactStatus(null), 5000)
        if (job.status === 'complete' || job.status === 'cancelled') {
          const message = job.status === 'complete' ? `Video generated: ${job.output_path || ''}` : job.progress || 'Video generation cancelled; the draft is still saved.'
          const feedback = mount.ownerDocument.getElementById('videoSaveFeedback')
          if (feedback) dispatchBridgeEvent(feedback, 'tara:video-feedback-state', { message, state: 'success' })
          dispatchBridgeEvent(mount.ownerDocument, 'tara:video-projects-refresh-request')
        }
        dispatchBridgeEvent(mount, 'tara:video-generation-finished')
        return
      }
      timer = window.setTimeout(() => void poll(), 750)
    }
    void poll()
    return () => { active = false; window.clearTimeout(timer) }
  }, [mount, jobId, setStatus])

  useEffect(() => {
    mount.disabled = pending || !generationEnabled || projectStatus !== 'draft' || duration > 30
    mount.title = unavailableReason
  }, [mount, pending, generationEnabled, projectStatus, duration, unavailableReason])

  // The mount itself is the real <button type="button"> created by
  // VideoProjectsList / videoProjectController, so the click handler lives on
  // it directly: native focus, Enter/Space activation and disabled semantics,
  // with no nested interactive span/button inside it.
  useEffect(() => {
    mount.type = 'button'
    const generate = async (event: Event) => {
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
    const onClick = (event: Event) => { void generate(event) }
    mount.addEventListener('click', onClick)
    return () => mount.removeEventListener('click', onClick)
  }, [mount, pending, generationEnabled, projectStatus, duration, readyLabel])

  return <>{label}{status && mount.parentElement ? createPortal(
    <small className="video-project-generation-status" role="status">
      {status.message}{status.percent != null ? ` · ${status.percent}%` : ''}
    </small>, mount.parentElement) : null}</>
}
