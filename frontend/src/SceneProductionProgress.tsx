export type ScenePipeline = {
  stage: string; status?: string; message?: string; total: number; images: number; animations: number
  steps?: Array<{ id: string; label: string; status: string; count?: number | null; total?: number | null }>
}

const statusLabels: Record<string, string> = {
  complete: 'Complete', active: 'In progress', waiting: 'Waiting', review: 'Awaiting approval',
  ready: 'Ready to export', paused: 'Paused', failed: 'Needs attention',
}

export default function SceneProductionProgress({ pipeline }: { pipeline: ScenePipeline }) {
  const steps = pipeline.steps || []
  const completed = steps.filter(step => step.status === 'complete').length
  return <section className="cat-video-card cat-scene-pipeline" aria-label="Video production pipeline">
    <strong>Video production pipeline</strong>
    <p role="status">{pipeline.message || 'Preparing video production…'}</p>
    {steps.length > 0 && <>
      <progress aria-label="Completed production checkpoints" max={steps.length} value={completed} />
      <small>{completed} of {steps.length} checkpoints complete</small>
      <ol>{steps.map((step, index) => <li key={step.id} data-status={step.status}
        aria-current={['active', 'review', 'ready', 'paused', 'failed'].includes(step.status) ? 'step' : undefined}>
        <span>{step.status === 'complete' ? '✓' : index + 1 + '.'} {step.label}</span>
        <small>{step.total != null && step.total > 0 && step.count != null
          ? `${step.count}/${step.total} · ${statusLabels[step.status] || step.status}`
          : statusLabels[step.status] || step.status}</small>
      </li>)}</ol>
    </>}
  </section>
}
