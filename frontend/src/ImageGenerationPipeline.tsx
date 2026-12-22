export type ImagePipelineState = {
  status: string
  stage?: string
  progress_percent?: number
  pipeline_steps?: { id: string; label: string; status: string }[]
  unit_progress?: { completed: number; total: number }
  error?: string
  note?: string
}

export default function ImageGenerationPipeline({ job }: { job: ImagePipelineState }) {
  const percent = Math.max(0, Math.min(100, Number(job.progress_percent || 0)))
  const units = job.unit_progress
  return <section className="image-generation-pipeline" aria-label="Image generation pipeline" aria-live="polite">
    <div className="image-pipeline-heading"><strong>Image generation pipeline</strong><span>{Math.round(percent)}%</span></div>
    <progress max={100} value={percent} aria-label="Estimated image generation progress" />
    {units && job.stage === 'render' && <small>Render steps: {units.completed} / {units.total}</small>}
    <ol>{(job.pipeline_steps || []).map(step => <li key={step.id} data-status={step.status}>
      <span aria-hidden="true">{step.status === 'complete' ? '✓' : step.status === 'active' ? '●' : step.status === 'failed' ? '×' : '○'}</span>
      {step.label}
    </li>)}</ol>
    {job.status === 'cancelling' && <small>Cancelling generation…</small>}
    {job.status === 'cancelled' && <small>Generation cancelled.</small>}
    {job.error && job.status === 'failed' && <small role="alert">{job.error}</small>}
    {job.note && <small>{job.note}</small>}
  </section>
}
