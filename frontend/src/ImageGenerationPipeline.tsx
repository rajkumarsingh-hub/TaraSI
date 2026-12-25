import { useEffect, useRef, useState } from 'react'

export type ImagePipelineState = {
  id?: string
  item_id?: string
  activity?: string
  status: string
  stage?: string
  current_operation?: string
  progress_percent?: number
  pipeline_steps?: { id: string; label: string; status: string }[]
  unit_progress?: { completed: number; total: number }
  elapsed_seconds?: number
  estimated_remaining_seconds?: number | null
  operation_log?: { event: string; timestamp?: number | string; operation?: string; stage?: string; elapsed_seconds?: number; status?: string; error?: string }[]
  error?: string
  note?: string
}

function formatTime(seconds: number) {
  const total = Math.max(0, Math.floor(seconds || 0))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const secs = total % 60
  return hours ? `${hours}h ${minutes}m ${secs}s` : minutes ? `${minutes}m ${secs}s` : `${secs}s`
}

function labelEvent(event: string) {
  return event.replaceAll('_', ' ').replace(/\b\w/g, value => value.toUpperCase())
}

export default function ImageGenerationPipeline({ job }: { job: ImagePipelineState }) {
  const percent = Math.max(0, Math.min(100, Number(job.progress_percent || 0)))
  const active = job.status === 'running' || job.status === 'cancelling'
  const complete = job.status === 'complete'
  const [clock, setClock] = useState({ elapsed: job.elapsed_seconds || 0, remaining: job.estimated_remaining_seconds || 0 })
  const previousJob = useRef(job.id)
  useEffect(() => {
    setClock(previous => job.id !== previousJob.current
      ? { elapsed: job.elapsed_seconds || 0, remaining: job.estimated_remaining_seconds || 0 }
      : { elapsed: Math.max(previous.elapsed, job.elapsed_seconds || 0), remaining: active
          ? previous.remaining <= 1
            ? Math.max(5, Math.min(job.estimated_remaining_seconds || 5, Math.max(5, (job.elapsed_seconds || previous.elapsed) * 0.15)))
            : Math.min(previous.remaining || job.estimated_remaining_seconds || 0, job.estimated_remaining_seconds || previous.remaining || 0)
          : job.estimated_remaining_seconds || 0 })
    previousJob.current = job.id
  }, [active, job.elapsed_seconds, job.estimated_remaining_seconds, job.id])
  useEffect(() => {
    if (!active) return
    const at = Date.now()
    const elapsedAt = job.elapsed_seconds || 0
    const remainingAt = job.estimated_remaining_seconds || 0
    const timer = window.setInterval(() => {
      const extra = (Date.now() - at) / 1000
      setClock({ elapsed: elapsedAt + extra, remaining: Math.max(1, remainingAt - extra) })
    }, 500)
    return () => window.clearInterval(timer)
  }, [active, job.elapsed_seconds, job.estimated_remaining_seconds, job.id])
  const events = job.operation_log || []
  const openCentralLog = () => document.dispatchEvent(new CustomEvent('tara:open-operation-log', { detail: { itemId: job.item_id || job.id, activity: job.activity || 'image' } }))
  return <section className="video-generation-pipeline image-pipeline-full" aria-label="Image generation pipeline" aria-live="polite">
    <div className="video-generation-current-operation">
      <span className={`video-generation-led ${active ? 'is-on' : complete ? 'is-complete' : 'is-off'}`} aria-hidden="true" />
      <span className="video-generation-current-label">Current operation</span>
      <strong>{job.current_operation || (complete ? 'Image generation completed' : job.status === 'failed' ? 'Image generation failed' : 'Preparing image generation')}</strong>
    </div>
    {(job.item_id || job.id) && <button type="button" className="video-generation-log-link" onClick={openCentralLog}>View {job.activity === 'character_image' ? 'character image' : 'image'} activity log</button>}
    <div className="video-generation-progress-heading">
      <span><b>Overall progress{active ? ' (estimated)' : ''}</b> · {job.status === 'failed' ? 'Image generation failed' : job.status === 'cancelled' ? 'Generation cancelled' : job.note || job.current_operation || 'Preparing image generation…'}</span>
      <strong>{percent.toFixed(1)}%</strong>
    </div>
    <div className="video-generation-progress-track" role="progressbar" aria-label="Image generation progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Number(percent.toFixed(1))}>
      <span style={{ width: `${percent}%` }} />
    </div>
    {(active || complete) && <div className="video-generation-timing">
      <span>{complete ? 'Completed in' : 'Elapsed'} <strong>{formatTime(clock.elapsed)}</strong></span>
      {active && <span>Estimated remaining <strong>~{formatTime(clock.remaining)}</strong></span>}
      {active && <small>Estimate adjusts as Tara observes progress and stage delays.</small>}
    </div>}
    {job.stage === 'render' && job.unit_progress && <div className="video-generation-frame-progress">Render units · {job.unit_progress.completed} / {job.unit_progress.total}</div>}
    <ol className="video-generation-steps image-pipeline-steps" aria-label="Image generation stages">
      {(job.pipeline_steps || []).map((step, index, all) => <li className={`video-generation-step is-${step.status}`} key={step.id}>
        <span className="video-generation-flow-node"><i className="video-generation-led" aria-hidden="true" /><span className="video-generation-flow-switch" aria-hidden="true"><i /></span></span>
        <span className="video-generation-step-label">{step.label}{step.status === 'skipped' ? ' · Skipped' : ''}</span>
        {index < all.length - 1 && <span className={`video-generation-flow-wire ${step.status === 'complete' ? 'is-complete' : step.status === 'active' && active ? 'is-running' : ''}`} aria-hidden="true"><i /></span>}
      </li>)}
    </ol>
    {job.status === 'cancelling' && <small>Cancelling generation…</small>}
    {job.error && (job.status === 'failed' || job.status === 'cancelled') && <details className="video-generation-error-details" open><summary>Full error details</summary><div>{job.error}</div></details>}
    <details className="video-generation-operation-log">
      <summary>Operation log <span>{events.length}</span></summary>
      {events.length ? <ol>{events.map((event, index) => <li key={`${event.timestamp || index}-${event.event}`}>
        <time>{event.timestamp ? new Date(typeof event.timestamp === 'number' && event.timestamp < 1e12 ? event.timestamp * 1000 : event.timestamp).toLocaleTimeString() : '—'}</time>
        <strong>{event.operation || labelEvent(event.event)}</strong>
        <span>{event.stage ? ` · ${labelEvent(event.stage)}` : ''}{event.elapsed_seconds != null ? ` · ${formatTime(event.elapsed_seconds)}` : ''}{event.status ? ` · ${event.status}` : ''}</span>
      </li>)}</ol> : <p>Tara’s image stages will be recorded here as they run.</p>}
    </details>
  </section>
}
