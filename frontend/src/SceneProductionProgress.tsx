import { useEffect, useState } from 'react'
import VideoGenerationPipeline, { type VideoPipelineStep } from './VideoGenerationPipeline'

export type ScenePipeline = {
  stage: string; status?: string; message?: string; total: number; images: number; animations: number
  steps?: Array<{ id: string; label: string; status: string; count?: number | null; total?: number | null; progress?: number | null; elapsed_seconds?: number | null; eta_seconds?: number | null; started_at?: number | null }>
  log?: Array<{ stage: string; message: string; at?: number }>
  elapsed_seconds?: number | null; eta_seconds?: number | null; started_at?: number | null; updated_at?: number | null
  preflight?: { scenes?: number; frames?: number; estimated_seconds?: number; warnings?: string[]; draft?: { width: number; height: number } } | null
}

const shortLabels: Record<string, string> = {
  planning: 'Plan Story', timing: 'Measure Timing', voice: 'Prepare Voice',
  references: 'References', reference_review: 'Approve References',
  images: 'Scene Images', image_review: 'Approve Images', model: 'Load Video Model',
  animations: 'Animate Scenes', video_review: 'Approve Animations',
  assembly: 'Join Scenes', sound: 'Mix Audio', sync: 'Synchronize Voice',
  lipdub: 'LipDub Refinement', lip_check: 'Lip-sync Check',
  narration_script: 'Narration Script', zoom: 'Zoom',
  quality: 'Verify Video/Audio', export: 'Save to Library', complete: 'Video Ready',
}

const statusMap: Record<string, VideoPipelineStep['status']> = {
  complete: 'complete', completed: 'complete', active: 'active', running: 'active',
  waiting: 'waiting', pending: 'waiting', skipped: 'skipped',
  review: 'active', ready: 'active', paused: 'cancelled', cancelled: 'cancelled', failed: 'failed',
}

export default function SceneProductionProgress({ pipeline }: { pipeline: ScenePipeline }) {
  // Backend already returns only applicable stages; drop any skipped
  // stage defensively so counts/percent match the visible snakeline.
  const steps = (pipeline.steps || []).filter(step => step.status !== 'skipped')
  const completed = steps.filter(step => step.status === 'complete').length
  const activeStep = steps.find(step => ['active', 'review', 'ready'].includes(step.status))
  const activeFraction = activeStep
    ? (activeStep.progress != null
      ? Math.min(1, Math.max(0, activeStep.progress))
      : activeStep.total != null && activeStep.total > 0 && activeStep.count != null
        ? Math.min(1, activeStep.count / activeStep.total) : 0.5)
    : 0
  const percent = steps.length
    ? Math.min(100, (completed + activeFraction) / steps.length * 100) : 0
  const complete = steps.length > 0 && completed === steps.length
  const running = Boolean(activeStep)
  // Live elapsed clock: tick every second while running so the UI
  // never shows a frozen elapsed value between backend polls.
  const [nowSeconds, setNowSeconds] = useState(() => Date.now() / 1000)
  useEffect(() => {
    if (!running) return
    const timer = window.setInterval(() => setNowSeconds(Date.now() / 1000), 1000)
    return () => window.clearInterval(timer)
  }, [running])
  const liveElapsed = pipeline.started_at != null && running
    ? Math.max(pipeline.elapsed_seconds ?? 0, nowSeconds - pipeline.started_at)
    : pipeline.elapsed_seconds
  const unifiedSteps: VideoPipelineStep[] = steps.map(step => ({
    id: step.id,
    // Render the backend-provided label as-is (new stage ids such as
    // narration_script/zoom need no frontend entry); the short-label
    // table and a humanised id are only fallbacks for a missing label.
    label: (step.label || shortLabels[step.id]
      || step.id.replaceAll('_', ' ').replace(/\b\w/g, value => value.toUpperCase()))
      + (step.total != null && step.total > 0 && step.count != null
        ? ` ${step.count}/${step.total}` : '')
      + (step.status === 'review' ? ' · Awaiting approval'
        : step.status === 'ready' ? ' · Ready to export'
        : step.status === 'paused' ? ' · Paused'
        : step.status === 'failed' ? ' · Needs attention' : ''),
    status: statusMap[step.status] || 'waiting',
  }))
  return <section className="cat-video-card cat-scene-pipeline" aria-label="Video production pipeline">
    <strong>Video production pipeline</strong>
    <small>{completed} of {steps.length} checkpoints complete
      {liveElapsed != null ? ` · ${Math.round(liveElapsed)}s elapsed` : ''}
      {pipeline.eta_seconds != null && running ? ` · ~${Math.round(pipeline.eta_seconds)}s left` : ''}
      {pipeline.preflight?.estimated_seconds != null ? ` · preflight ~${Math.round(pipeline.preflight.estimated_seconds)}s render` : ''}
    </small>
    {(pipeline.preflight?.warnings || []).map(warning => <small key={warning} role="status">{warning}</small>)}
    <VideoGenerationPipeline
      progress={pipeline.message || 'Preparing video production…'}
      progressPercent={percent}
      steps={unifiedSteps}
      unifiedSteps={unifiedSteps}
      complete={complete}
      running={running}
      currentOperation={pipeline.message || ''}
      phase={pipeline.stage}
      operationLog={(pipeline.log || []).map(entry => ({
        event: entry.stage,
        operation: entry.message,
        timestamp: entry.at ? entry.at * 1000 : undefined,
      }))}
    />
  </section>
}
