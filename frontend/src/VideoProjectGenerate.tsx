import { useEffect, useState, type MouseEvent } from 'react'
import { createPortal } from 'react-dom'
import { dispatchBridgeEvent } from './bridgeEvent'
import VideoGenerationPipeline, { type VideoFrameProgress, type VideoPipelineStep } from './VideoGenerationPipeline'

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
  const [pipeline, setPipeline] = useState<{ progress: string; percent: number; steps: VideoPipelineStep[]; elapsed?: number; remaining?: number | null; frames?: VideoFrameProgress | null; operation?: string; complete?: boolean; running?: boolean } | null>(null)
  const defaultSteps: VideoPipelineStep[] = [
    { id: 'prepare', label: 'Prepare project', status: 'active' },
    { id: 'load_model', label: 'Load video model', status: 'waiting' },
    { id: 'render', label: 'Generate video frames', status: 'waiting' },
    { id: 'review', label: 'Review video', status: 'waiting' },
    { id: 'export', label: 'Finalize export', status: 'waiting' },
  ]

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
      setPipeline({ progress: 'Queued local video generation…', percent: 2, steps: defaultSteps })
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
      let job: { status?: string; output_path?: string; progress?: string; current_operation?: string; progress_percent?: number; pipeline_steps?: VideoPipelineStep[]; elapsed_seconds?: number; estimated_remaining_seconds?: number | null; frame_progress?: VideoFrameProgress | null }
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
      const terminal = job.status === 'complete' || job.status === 'failed' || job.status === 'cancelled'
      setPipeline({ progress: job.progress || 'Generating video locally…', percent: Number(job.progress_percent || 0), steps: Array.isArray(job.pipeline_steps) ? job.pipeline_steps : defaultSteps, elapsed: job.elapsed_seconds, remaining: job.estimated_remaining_seconds, frames: job.frame_progress, operation: job.current_operation, complete: job.status === 'complete', running: !terminal })
      setStatus(job.status === 'complete' ? `Video saved: ${job.output_path || ''}` : job.progress || 'Generating video locally…')
      if (job.status === 'complete' || job.status === 'failed' || job.status === 'cancelled') {
        if (job.status === 'complete') setPipeline({ progress: job.progress || 'Video generated.', percent: 100, steps: (job.pipeline_steps || []).map(step => ({ ...step, status: step.status === 'skipped' ? 'skipped' : 'complete' })), elapsed: job.elapsed_seconds, remaining: 0, frames: job.frame_progress, operation: job.current_operation, complete: true, running: false })
        window.setTimeout(() => setPipeline(null), 5000)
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

  return <>{<span onClick={generate}>{label}</span>}{pipeline && mount.parentElement ? createPortal(<VideoGenerationPipeline progress={pipeline.progress} progressPercent={pipeline.percent} steps={pipeline.steps} frameProgress={pipeline.frames} currentOperation={pipeline.operation} elapsedSeconds={pipeline.elapsed} estimatedRemainingSeconds={pipeline.remaining} complete={pipeline.complete} running={pipeline.running} />, mount.parentElement) : null}</>
}
