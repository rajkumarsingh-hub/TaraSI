import { useEffect, useState } from 'react'
import { apiGet, type PipelineQueueItem, type PipelineQueueResponse } from './apiTypes'

// Compact queue summary only (count + titles + waiting/active). The full
// snakeline panel belongs to the screen that owns each job; this widget must
// never render a second VideoGenerationPipeline on any tab/phase.
export default function PipelineQueue() {
  const [pipelines, setPipelines] = useState<PipelineQueueItem[]>([])
  const [open, setOpen] = useState(false)
  useEffect(() => {
    let live = true
    const refresh = async () => {
      try {
        const result = await apiGet<PipelineQueueResponse>('/api/pipelines/queue')
        if (live) setPipelines(Array.isArray(result.pipelines) ? result.pipelines : [])
      } catch { /* a disconnected service has no current queue to show */ }
    }
    void refresh()
    const timer = window.setInterval(() => void refresh(), 1200)
    return () => { live = false; window.clearInterval(timer) }
  }, [])
  useEffect(() => {
    if (!open) return
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false)
    }
    window.addEventListener('keydown', closeOnEscape)
    return () => window.removeEventListener('keydown', closeOnEscape)
  }, [open])
  if (pipelines.length < 2) return null
  return <div className="pipeline-queue-widget">
    <button type="button" className="pipeline-queue-toggle" aria-expanded={open}
      aria-label={`Pipeline queue, ${pipelines.length} jobs: ${pipelines.map(pipeline => pipeline.name).join(', ')}`}
      onClick={() => setOpen(value => !value)}>
      Pipeline queue · {pipelines.length}
    </button>
    {open && <section className="pipeline-queue-panel" aria-label="Pipeline queue">
      <header><strong>Pipeline queue</strong><button type="button" aria-label="Close pipeline queue" onClick={() => setOpen(false)}>×</button></header>
      <ol>{pipelines.map((pipeline, index) => <li key={pipeline.job_id} data-status={pipeline.status}>
        <span className="pipeline-queue-order">{index + 1}</span>
        <span><strong>{pipeline.name}</strong><small>{pipeline.status === 'running' ? 'Active' : 'Waiting for resources'}</small></span>
      </li>)}</ol>
    </section>}
  </div>
}
