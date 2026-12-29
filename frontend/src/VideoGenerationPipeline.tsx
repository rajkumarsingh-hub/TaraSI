import { Fragment, useEffect, useRef, useState } from 'react'

export type VideoPipelineStep = { id: string; label: string; status: 'waiting' | 'active' | 'complete' | 'failed' | 'cancelled' | 'skipped' }
export type VideoFrameProgress = {
  kind: 'render_estimate' | 'review' | 'rendered' | 'retake'
  completed: number
  total: number
  unit?: 'frames' | 'pairs' | 'steps'
  version?: number
  start_frame?: number
  end_frame?: number
  target_start_frame?: number
  target_end_frame?: number
}
export type VideoReviewSummary = { attempts: number; frame_rate: number; review_mode?: 'targeted' | 'full'; unresolved_ranges: Array<{ start: number; end: number }>; seam_history?: Array<{ frame: number; attempt: number; previous_score: number; candidate_score: number; accepted: boolean }>; continuity?: { passed: boolean; threshold: number; seams: Array<{ frame: number; score: number; passed: boolean; confident: boolean }> } | null }
export type VideoRunMetrics = { total_seconds: number; prepare_seconds: number; overhead_seconds: number; final: boolean; basis: string; phases: { render_seconds: number | null; review_seconds: number | null; export_seconds: number | null }; operations?: Record<string, number>; profile?: Record<string, number | null> }
export type VideoProcessingState = { mode: 'serial' | 'parallel' | 'idle'; measuring: boolean }
export type VideoOperationEvent = { event: string; timestamp?: string | number; operation?: string; progress_percent?: number; frames_completed?: number; frames_total?: number; frames_checked?: number; transitions_checked?: number; score?: number; exit_code?: number; error_type?: string; elapsed_seconds?: number; iteration?: number; start_frame?: number; end_frame?: number; serial_batch_seconds?: number | null; parallel_pair_seconds?: number | null; serial_estimate_seconds?: number | null; overlap_seconds?: number | null; overlap_accepted?: boolean | null }
export type VideoResourceSnapshot = {
  sampled_at?: string | number
  phase?: string
  cpu_count?: number | null
  total_mb?: number | null
  available_estimate_mb?: number | null
  availability_method?: string
  gpu_memory_mb?: number | null
  gpu_active_mb?: number | null
  gpu_cache_mb?: number | null
  gpu_recommended_mb?: number | null
  gpu_memory_method?: string
  processes?: Record<string, { rss_mb?: number; cpu_percent_interval?: number | null }>
  worker_rss_mb?: number | null
  worker_cpu_average?: number | null
  sample_count?: number
  min_available_mb?: number | null
  peak_worker_rss_mb?: number | null
  memory_condition?: string
  max_concurrent_generators?: number
  max_concurrent_reviewers?: number
  max_review_requests?: number
  allow_generator_review_overlap?: boolean
  allow_retake_review_overlap?: boolean
}

function eventLabel(event: VideoOperationEvent): string {
  if (event.operation) return event.operation
  return String(event.event || 'Operation').replaceAll('_', ' ').replace(/\b\w/g, value => value.toUpperCase())
}

function formatTime(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const secs = total % 60
  return hours ? `${hours}h ${minutes}m ${secs}s` : minutes ? `${minutes}m ${secs}s` : `${secs}s`
}

function eventMillis(value: string | number | undefined): number {
  if (typeof value === 'number') return value < 1e12 ? value * 1000 : value
  return value ? Date.parse(value) : NaN
}

function remainingEstimate(elapsed: number, percent: number, reported?: number | null): number {
  if (typeof reported === 'number' && Number.isFinite(reported) && reported > 0) return Math.max(5, reported)
  return Math.max(5, elapsed > 0 ? elapsed * (100 - Math.max(1, Math.min(99, percent))) / Math.max(1, percent) : 60)
}

const operationNames: Record<string, string> = {
  render: 'Full clip rendering', render_serial: 'Serial scenes', render_parallel: 'Parallel scenes',
  render_audio: 'Continuous audio', render_assemble: 'Scene assembly', review: 'Visual review',
  review_serial: 'Serial review', review_parallel: 'Parallel review', review_probe: 'Review measurement',
  review_seams: 'Scene continuity', repair_seams: 'Repairing scene joins', recheck_seams: 'Checking repaired joins', retake: 'Retakes', retake_overlap: 'Retake and review overlap',
  recheck: 'Recheck', export: 'Export',
}

export default function VideoGenerationPipeline({
  progress,
  progressPercent,
  steps = [],
  frameProgress,
  elapsedSeconds,
  actualDurationSeconds,
  estimatedRemainingSeconds,
  complete = false,
  running = true,
  currentOperation = '',
  operationLog = [],
  phase = '',
  resourceSnapshot,
  reviewSummary,
  runMetrics,
  processing,
  characterVideo = false,
  itemId = '',
  activity = 'video',
  sceneProduction = false,
  narrationRequested = false,
  subtitlesRequested = false,
  audioRequested = false,
  assemblyNeeded = false,
  unifiedSteps,
}: {
  progress: string
  progressPercent: number
  steps?: VideoPipelineStep[]
  frameProgress?: VideoFrameProgress | null
  elapsedSeconds?: number
  actualDurationSeconds?: number | null
  estimatedRemainingSeconds?: number | null
  complete?: boolean
  running?: boolean
  currentOperation?: string
  operationLog?: VideoOperationEvent[]
  phase?: string
  resourceSnapshot?: VideoResourceSnapshot | null
  reviewSummary?: VideoReviewSummary | null
  runMetrics?: VideoRunMetrics | null
  processing?: VideoProcessingState | null
  characterVideo?: boolean
  itemId?: string
  activity?: string
  sceneProduction?: boolean
  narrationRequested?: boolean
  subtitlesRequested?: boolean
  audioRequested?: boolean
  assemblyNeeded?: boolean
  unifiedSteps?: VideoPipelineStep[]
}) {
  const percent = Math.max(0, Math.min(100, Number(progressPercent) || 0))
  const active = running && !complete
  const pipelineRef = useRef<HTMLDivElement | null>(null)
  const [pipelineColumns, setPipelineColumns] = useState(5)
  useEffect(() => {
    const element = pipelineRef.current
    if (!element) return
    const update = () => setPipelineColumns(Math.min(5, Math.max(1, Math.floor(element.clientWidth / 145))))
    update()
    // ResizeObserver is absent in some webviews/jsdom; the initial column
    // count above still applies, resizing just won't reflow the snakeline.
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(update)
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  const visibleLog = operationLog.filter(entry => entry.event !== 'resource_sample')
  const started = operationLog.find(entry => entry.event === 'generation_started')?.timestamp
  const ended = [...operationLog].reverse().find(entry => entry.event === 'generation_complete')?.timestamp
  const timestampDuration = started != null && ended != null
    ? (eventMillis(ended) - eventMillis(started)) / 1000 : NaN
  const finalElapsed = actualDurationSeconds != null && Number.isFinite(actualDurationSeconds) && actualDurationSeconds >= 0
    ? actualDurationSeconds : Number.isFinite(timestampDuration) && timestampDuration >= 0
      ? timestampDuration : runMetrics?.final ? runMetrics.total_seconds
        : elapsedSeconds != null && Number.isFinite(elapsedSeconds) && elapsedSeconds >= 0 ? elapsedSeconds : undefined
  // Older projects may retain the estimated duration in their progress text.
  // Replace only that timing prefix, keeping the review result that follows it.
  const displayProgress = complete && /^Video generated in [^.]+\./i.test(progress)
    ? progress.replace(/^Video generated in [^.]+\./i,
      finalElapsed == null ? 'Video generation completed.' : `Video generated in ${formatTime(finalElapsed)}.`)
    : progress
  const failure = !active && /^Generation failed\b/i.test(displayProgress || '')
  const [clock, setClock] = useState({ elapsed: elapsedSeconds || 0, remaining: remainingEstimate(elapsedSeconds || 0, percent, estimatedRemainingSeconds) })
  const runIdentity = String(operationLog.find(entry => entry.event === 'generation_started')?.timestamp || phase)
  const previousRun = useRef<string | null>(null)
  useEffect(() => {
    const reported = remainingEstimate(elapsedSeconds || 0, percent, estimatedRemainingSeconds)
    setClock(previous => previousRun.current === runIdentity
      ? { elapsed: Math.max(previous.elapsed, elapsedSeconds || 0), remaining: active ? Math.min(previous.remaining, reported) : reported }
      : { elapsed: elapsedSeconds || 0, remaining: reported })
    previousRun.current = runIdentity
  }, [active, elapsedSeconds, estimatedRemainingSeconds, percent, runIdentity])
  useEffect(() => {
    if (!active) return
    const startedAt = Date.now()
    const baseElapsed = elapsedSeconds || 0
    const baseRemaining = remainingEstimate(baseElapsed, percent, estimatedRemainingSeconds)
    const timer = window.setInterval(() => {
      const seconds = (Date.now() - startedAt) / 1000
      const remaining = baseRemaining > seconds ? Math.max(1, baseRemaining - seconds) : Math.max(5, (baseElapsed + seconds) * 0.15)
      setClock({ elapsed: baseElapsed + seconds, remaining })
    }, 250)
    return () => window.clearInterval(timer)
  }, [elapsedSeconds, estimatedRemainingSeconds, percent, active])
  const retaking = active && (frameProgress?.kind === 'retake' || currentOperation.toLowerCase().includes('retaking'))
  const generationActive = active && (['load_model', 'render'].includes(phase) || retaking)
  const reviewActive = active && phase === 'review' && (!retaking || processing?.mode === 'parallel')
  const workerState = (ids: string[], isActive: boolean, isComplete: boolean) => isActive ? 'Running'
    : steps.some(step => ids.includes(step.id) && step.status === 'failed') ? 'Failed'
      : steps.some(step => ids.includes(step.id) && step.status === 'cancelled') ? 'Cancelled'
        : isComplete || ids.some(id => steps.find(step => step.id === id)?.status === 'complete') ? 'Complete' : 'Idle'
  const generationState = workerState(['load_model', 'render'], generationActive, complete)
  const reviewState = steps.find(step => step.id === 'review')?.status === 'skipped' ? 'Skipped' : workerState(['review'], reviewActive, complete && steps.find(step => step.id === 'review')?.status === 'complete')
  const processingMode = active ? processing?.mode || 'idle' : 'idle'
  const processingScope = retaking ? (processingMode === 'parallel' ? 'Retakes and review' : 'Retakes') : ({ prepare: 'Preparation', load_model: 'Model loading', render: 'Video generation', review: 'Review', export: 'Export' } as Record<string, string>)[phase] || 'Pipeline'
  // Backend-provided steps render as-is whenever they are not the legacy
  // coarse phase list (prepare/load_model/render/review/export) that this
  // component expands into detailed stages. That covers new stage ids
  // (e.g. narration_script, zoom) and pipelines with no model/animation/
  // lipdub stages at all, without any frontend stage table to update.
  // An explicitly provided unifiedSteps (even empty, while the backend
  // has not reported stages yet) also wins over the legacy expansion.
  const legacyPhaseIds = new Set(['prepare', 'load_model', 'render', 'review', 'export'])
  const backendSteps = unifiedSteps !== undefined ? unifiedSteps
    : characterVideo ? undefined
      : steps.length && steps.some(step => !legacyPhaseIds.has(step.id)) ? steps
        : steps.length && !steps.some(step => step.id === 'load_model') ? steps
          : undefined
  const simpleFlow = characterVideo || backendSteps !== undefined || steps.some(step => step.id === 'review' && step.status === 'skipped')
  const activePhase = phase || steps.find(step => ['active', 'failed', 'cancelled'].includes(step.status))?.id || ''
  const statusOf = (ids: string[]): VideoPipelineStep['status'] => {
    const states = ids.map(id => steps.find(step => step.id === id)?.status).filter((state): state is VideoPipelineStep['status'] => Boolean(state))
    if (states.includes('failed')) return 'failed'
    if (states.includes('cancelled')) return 'cancelled'
    if (states.some(state => state === 'active')) return 'active'
    if (states.length && states.every(state => state === 'complete' || state === 'skipped')) return 'complete'
    return 'waiting'
  }
  const visibleSteps: VideoPipelineStep[] = backendSteps !== undefined ? backendSteps : characterVideo
    ? (() => {
        const operation = currentOperation.toLowerCase()
        const activeIndex = operation.includes('prepare project') ? 0
          : operation.includes('prepare character') ? 1
            : operation.includes('synchron') ? 6
              : /voice|speech|synthesi|dialogue/.test(operation) ? 2
                : operation.includes('load video model') || activePhase === 'load_model' ? 3
              : operation.includes('animation stage') || activePhase === 'render' && !operation.includes('assemble') && !operation.includes('synchron') ? 4
                : operation.includes('assemble video') ? 5
                    : operation.includes('review video') || operation.includes('ready for review') || operation.includes('visual review') || activePhase === 'review' ? 7
                      : operation.includes('checking finished video') ? 7
                        : operation.includes('finaliz') || operation.includes('saving') || activePhase === 'export' ? 8 : 0
        const failedIndex = failure ? activeIndex : -1
        const cancelled = !running && !complete && !failure
        const labels = ['Prepare Project', 'Prepare Character', "Prepare Character’s Voice", 'Load Video Model', 'Animate Scenes', 'Assemble Video', 'Synchronize Voice', 'Review Video/Audio', 'Finalize Export']
        return labels.map((label, index) => ({ id: `character_stage_${index + 1}`, label,
          status: complete ? 'complete' : index < activeIndex ? 'complete' : index === activeIndex && failedIndex >= 0 ? 'failed' : index === activeIndex && cancelled ? 'cancelled' : index === activeIndex ? 'active' : 'waiting' }))
      })()
    : (() => {
        const op = currentOperation.toLowerCase()
        const phaseRank: Record<string, number> = { prepare: 0, load_model: 1, render: 2, review: 3, export: 4, complete: 5, failed: 5, cancelled: 5 }
        const rank = phaseRank[activePhase] ?? 0
        const reached = (minimum: number) => complete || rank > minimum
        const raw = (ids: string[]) => statusOf(ids)
        const stage = (id: string): VideoPipelineStep['status'] => {
          if (complete) return 'complete'
          if (failure && ((id === 'verify_export' && rank >= 4) || (id === 'update_library' && op.includes('saving')))) return 'failed'
          if (!running && !failure && id === (rank >= 4 ? 'finalize_export' : 'review_repair')) return 'cancelled'
          if (id === 'planning') return 'complete'
          if (id === 'prepare_character') return activePhase === 'prepare' && percent < 5 ? 'active' : reached(0) ? 'complete' : 'waiting'
          if (id === 'review_references' || id === 'generate_scene_images' || id === 'review_scenes') return 'complete'
          if (id === 'load_model') return raw(['load_model'])
          const animationOperation = /\banimat(?:e|ing|ion)\b|animation stage/.test(op)
          if (id === 'generate_scenes') return activePhase === 'render' && !animationOperation && percent < 24 ? 'active' : reached(2) ? 'complete' : 'waiting'
          if (id === 'animate_scenes') return activePhase === 'render' && (animationOperation || percent >= 24) ? 'active' : reached(2) ? 'complete' : 'waiting'
          if (id === 'assemble_video') return !assemblyNeeded ? 'skipped' : op.includes('assembl') ? 'active' : reached(2) ? 'complete' : 'waiting'
          if (id === 'prepare_narration') return !narrationRequested ? 'skipped' : op.includes('narrat') || op.includes('speech') ? 'active' : reached(2) ? 'complete' : 'waiting'
          if (id === 'review_repair') return raw(['review'])
          if (id === 'prepare_subtitles') return !subtitlesRequested ? 'skipped' : op.includes('subtitle') ? 'active' : reached(3) ? 'complete' : 'waiting'
          if (id === 'prepare_audio') return !audioRequested ? 'skipped' : op.includes('audio') || op.includes('track') ? 'active' : reached(3) ? 'complete' : 'waiting'
          if (id === 'verify_export') return op.includes('checking finished') || op.includes('verify') ? 'active' : reached(4) ? 'complete' : 'waiting'
          if (id === 'update_library') return op.includes('saving') && op.includes('library') ? 'active' : reached(4) ? 'complete' : 'waiting'
          return 'waiting'
        }
        const all: VideoPipelineStep[] = [
          { id: 'planning', label: 'Planning', status: stage('planning') },
          { id: 'prepare_character', label: 'Prepare Character', status: stage('prepare_character') },
          ...(sceneProduction ? [
            { id: 'review_references', label: 'Review References', status: stage('review_references') },
            { id: 'generate_scene_images', label: 'Generate Scenes', status: stage('generate_scene_images') },
            { id: 'review_scenes', label: 'Review Scenes', status: stage('review_scenes') },
          ] : []),
          { id: 'load_model', label: 'Load Video Model', status: stage('load_model') },
          { id: 'generate_scenes', label: 'Generate Scenes', status: stage('generate_scenes') },
          { id: 'animate_scenes', label: 'Animate Scenes', status: stage('animate_scenes') },
          { id: 'assemble_video', label: 'Assemble Video', status: stage('assemble_video') },
          { id: 'prepare_narration', label: 'Prepare Narration', status: stage('prepare_narration') },
          { id: 'review_repair', label: 'Review/Repair Scenes', status: stage('review_repair') },
          { id: 'prepare_subtitles', label: 'Prepare Subtitles', status: stage('prepare_subtitles') },
          { id: 'prepare_audio', label: 'Prepare Audio Tracks', status: stage('prepare_audio') },
          { id: 'verify_export', label: 'Verify Export', status: stage('verify_export') },
          { id: 'update_library', label: 'Update Library', status: stage('update_library') },
        ]
        return all
      })()
  // Only applicable stages appear in the snakeline: conditional stages
  // (narration, subtitles, audio, assembly, LipDub, approvals, ...) that
  // this generation does not need are omitted, not shown as skipped, so
  // the stage count and per-stage progress reflect the actual work.
  const applicableSteps = visibleSteps.filter(step => step.status !== 'skipped')
  const animationSubstage = currentOperation.match(/Animation stage \d+ of \d+/i)?.[0]
  const stageRows = Array.from({ length: Math.ceil(applicableSteps.length / pipelineColumns) }, (_, index) =>
    applicableSteps.slice(index * pipelineColumns, (index + 1) * pipelineColumns))
  const stageProgress = (step: VideoPipelineStep) => {
    if (step.status === 'complete' || step.status === 'skipped') return 100
    if (step.status !== 'active') return 0
    if (step.id === 'animate_scenes' && frameProgress?.total) {
      return Math.max(0, Math.min(100, frameProgress.completed / frameProgress.total * 100))
    }
    const index = applicableSteps.findIndex(candidate => candidate.id === step.id)
    const stageSpan = 100 / Math.max(1, applicableSteps.length)
    return Math.max(0, Math.min(100, (percent - index * stageSpan) / stageSpan * 100))
  }
  const openCentralLog = () => document.dispatchEvent(new CustomEvent('tara:open-operation-log', { detail: { itemId, activity } }))
  return <div ref={pipelineRef} className="video-generation-pipeline" aria-live="polite">
    <div className="video-generation-current-operation">
      <span className={`video-generation-led ${active ? 'is-on' : complete ? 'is-complete' : 'is-off'}`} aria-hidden="true" />
      <span className="video-generation-current-label">Current operation</span>
      <strong>{currentOperation || progress || 'Waiting to start'}</strong>
    </div>
    {itemId && <button type="button" className="video-generation-log-link" onClick={openCentralLog}>View {characterVideo ? 'character video' : 'video'} activity log</button>}
    {!simpleFlow && <><div className="video-generation-worker-status">
      <span><i className={`video-generation-led ${generationActive ? 'is-on' : 'is-off'}`} /> Generation <b>{generationState}</b></span>
      <span><i className={`video-generation-led ${reviewActive ? 'is-on' : 'is-off'}`} /> Review <b>{reviewState}</b></span>
    </div>
    <div className="video-generation-worker-status" aria-label="Processing mode">
      <span><b>Processing</b></span>
      <span><i className={`video-generation-led ${processingMode === 'serial' ? 'is-on' : processingMode === 'parallel' ? 'is-off' : ''}`} aria-hidden="true" /> {processingMode === 'serial' ? <b>Serial</b> : 'Serial'}</span>
      <span><i className={`video-generation-led ${processingMode === 'parallel' ? 'is-on' : processingMode === 'serial' ? 'is-off' : ''}`} aria-hidden="true" /> {processingMode === 'parallel' ? <b>Parallel</b> : 'Parallel'}</span>
      <span>{processingMode === 'idle' ? 'Idle' : `${processingScope}${processing?.measuring ? ' · Measuring' : ''}`}</span>
    </div></>}
    <div className="video-generation-progress-heading">
      <span><b>Overall progress{active ? ' (estimated)' : ''}</b> · {failure ? 'Generation failed' : displayProgress || 'Preparing video generation…'}</span>
      <strong>{percent.toFixed(1)}%</strong>
    </div>
    {failure && <details className="video-generation-error-details" open>
      <summary>Full error details</summary><div>{displayProgress}</div>
    </details>}
    <div className="video-generation-progress-track" role="progressbar" aria-label="Video generation progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Number(percent.toFixed(1))}>
      <span style={{ width: `${percent}%` }} />
    </div>
    {reviewSummary && <div className="video-generation-resource-snapshot">
      <strong>Review results</strong>
      {reviewSummary.review_mode && <span>{reviewSummary.review_mode === 'targeted' ? 'Key moments and shot continuity reviewed' : 'Full frame review'}</span>}
      <span>{reviewSummary.attempts} retake round{reviewSummary.attempts === 1 ? '' : 's'} · {reviewSummary.unresolved_ranges.length} unresolved ranges</span>
      {!!reviewSummary.seam_history?.length && <details><summary>Scene join repair attempts · {reviewSummary.seam_history.filter(s => s.accepted).length} retained</summary>
        <ul style={{ maxHeight: 180, overflowY: 'auto' }}>{reviewSummary.seam_history.map((s, index) => <li key={index}>
          {reviewSummary.frame_rate > 0 ? `${(s.frame / reviewSummary.frame_rate).toFixed(2)} s` : `Frame ${s.frame}`} · Attempt {s.attempt} · {s.previous_score} → {s.candidate_score} · {s.accepted ? 'Retained' : 'Original retained'}
        </li>)}</ul>
      </details>}
      {reviewSummary.continuity && <details><summary>Scene continuity · {reviewSummary.continuity.seams.filter(s => s.passed).length}/{reviewSummary.continuity.seams.length} joins passed</summary>
        <ul>{reviewSummary.continuity.seams.map(seam => <li key={seam.frame}>{reviewSummary.frame_rate > 0 ? `${(seam.frame / reviewSummary.frame_rate).toFixed(2)} s` : `Frame ${seam.frame}`} · {seam.confident ? `${seam.score}/100` : 'Unverified'} · {seam.passed ? 'Passed' : 'Needs review'}</li>)}</ul></details>}
      {reviewSummary.unresolved_ranges.length > 0 && <details><summary>Show unresolved ranges</summary>
        <ul style={{ maxHeight: 180, overflowY: 'auto' }}>{reviewSummary.unresolved_ranges.map((range, index) =>
          <li key={index}>{reviewSummary.frame_rate > 0
            ? `${(range.start / reviewSummary.frame_rate).toFixed(2)}–${(range.end / reviewSummary.frame_rate).toFixed(2)} s`
            : `Frames ${range.start}–${range.end}`}</li>)}</ul>
      </details>}
    </div>}
    {runMetrics && <div className="video-generation-resource-snapshot">
      <strong>Run timing {runMetrics.final ? '· Final' : '· Live'}</strong>
      <span>Prepare: {formatTime(runMetrics.prepare_seconds)} · Render: {runMetrics.phases.render_seconds == null ? '—' : formatTime(runMetrics.phases.render_seconds)} · Review: {runMetrics.phases.review_seconds == null ? '—' : formatTime(runMetrics.phases.review_seconds)} · Export: {runMetrics.phases.export_seconds == null ? '—' : formatTime(runMetrics.phases.export_seconds)}</span>
      <span>Total: {formatTime(runMetrics.total_seconds)} · Other: {formatTime(runMetrics.overhead_seconds)}</span>
      {runMetrics.profile && <details><summary>Performance profile</summary>
        <ul>{Object.entries(runMetrics.profile).map(([key, seconds]) =>
          <li key={key}>{({ model_load_seconds: 'Model loading', prompt_encoding_seconds: 'Prompt encoding',
            asset_handoff_seconds: 'Asset handoff (including verification)', queue_wait_seconds: 'Queue wait' } as Record<string, string>)[key] || key}: {seconds == null ? 'Unavailable' : formatTime(seconds)}</li>)}</ul>
        <small>Measured worker times can overlap across scenes.</small>
      </details>}
      {runMetrics.operations && <details><summary>Operation timing</summary><ul>{Object.entries(runMetrics.operations).map(([key, seconds]) =>
        <li key={key}>{operationNames[key] || key}: {formatTime(seconds)}</li>)}</ul></details>}
      <small>{runMetrics.basis}</small>
    </div>}
    {(elapsedSeconds !== undefined || active || (complete && runMetrics?.final)) && <div className="video-generation-timing">
      <span>{complete ? 'Completed in' : 'Elapsed'} <strong>{complete ? (finalElapsed == null ? 'Unavailable' : formatTime(finalElapsed)) : formatTime(clock.elapsed)}</strong></span>
      {!complete && <span>Estimated remaining <strong>~{formatTime(clock.remaining)}</strong></span>}
      {!complete && <small>Estimate adjusts as Tara observes progress and stage delays.</small>}
    </div>}
    {frameProgress && (frameProgress.total > 0 || frameProgress.version) && <div className="video-generation-frame-progress">
      {frameProgress.version && <>Version {frameProgress.version} · </>}
      {frameProgress.target_start_frame != null && frameProgress.target_end_frame != null &&
        <>Target frames {frameProgress.target_start_frame + 1}–{frameProgress.target_end_frame} · </>}
      {frameProgress.start_frame != null && frameProgress.end_frame != null &&
        <>Current frames {frameProgress.start_frame + 1}–{frameProgress.end_frame} · </>}
      {frameProgress.kind === 'render_estimate' ? (frameProgress.unit === 'steps' ? 'Denoising steps' : 'Estimated render work') : frameProgress.kind === 'review' ? 'Reviewed' : frameProgress.kind === 'retake' ? 'Generating' : 'Rendered output'}
      {frameProgress.total > 0 && <> · {frameProgress.kind === 'render_estimate' && frameProgress.unit !== 'steps' ? '~' : ''}{Math.min(frameProgress.total, Math.max(0, frameProgress.completed)).toLocaleString()} / {frameProgress.total.toLocaleString()} {frameProgress.unit || 'frames'}</>}
    </div>}
    {resourceSnapshot && <div className="video-generation-resource-snapshot" aria-label="Latest system resource sample">
      <strong>Resource sample</strong>
      <span>{resourceSnapshot.available_estimate_mb !== undefined && resourceSnapshot.available_estimate_mb !== null ? `${(resourceSnapshot.available_estimate_mb / 1024).toFixed(1)} GB estimated available` : 'Available system memory unavailable'}</span>
      <span>{resourceSnapshot.total_mb ? `${(resourceSnapshot.total_mb / 1024).toFixed(1)} GB RAM` : ''}{resourceSnapshot.cpu_count ? ` · ${resourceSnapshot.cpu_count} CPU threads` : ''}</span>
      {resourceSnapshot.worker_rss_mb != null && <span>Worker: {resourceSnapshot.worker_rss_mb.toFixed(0)} MB RSS{resourceSnapshot.worker_cpu_average != null ? ` · ${resourceSnapshot.worker_cpu_average.toFixed(1)}% reported CPU` : ''}</span>}
      {resourceSnapshot.sample_count != null && <span>{resourceSnapshot.sample_count} samples{resourceSnapshot.min_available_mb != null ? ` · Minimum available ${(resourceSnapshot.min_available_mb / 1024).toFixed(1)} GB` : ''}{resourceSnapshot.peak_worker_rss_mb != null ? ` · Peak worker RSS ${(resourceSnapshot.peak_worker_rss_mb / 1024).toFixed(1)} GB` : ''}</span>}
      {resourceSnapshot.max_concurrent_generators != null && <span>Scheduling: {resourceSnapshot.max_concurrent_generators} generator · {resourceSnapshot.max_review_requests ?? 1} review requests maximum · {resourceSnapshot.allow_generator_review_overlap ? 'Overlap enabled' : 'Sequential main stages'}{resourceSnapshot.allow_retake_review_overlap ? ' · Retake review overlap conditional' : ''}{resourceSnapshot.memory_condition ? ` · Memory ${resourceSnapshot.memory_condition}` : ''}</span>}
      {resourceSnapshot.processes?.worker && <span>Worker: {resourceSnapshot.processes.worker.rss_mb ?? '—'} MB RSS{resourceSnapshot.processes.worker.cpu_percent_interval !== null && resourceSnapshot.processes.worker.cpu_percent_interval !== undefined ? ` · ${resourceSnapshot.processes.worker.cpu_percent_interval}% CPU` : ''}</span>}
      {resourceSnapshot.processes?.renderer && <span>Renderer: {resourceSnapshot.processes.renderer.rss_mb ?? '—'} MB RSS{resourceSnapshot.processes.renderer.cpu_percent_interval !== null && resourceSnapshot.processes.renderer.cpu_percent_interval !== undefined ? ` · ${resourceSnapshot.processes.renderer.cpu_percent_interval}% CPU` : ''}</span>}
      <small>{resourceSnapshot.gpu_memory_mb == null ? 'GPU renderer telemetry unavailable' : `Tara GPU allocator: ${(resourceSnapshot.gpu_memory_mb / 1024).toFixed(1)} GB${resourceSnapshot.gpu_recommended_mb != null ? ` / ${(resourceSnapshot.gpu_recommended_mb / 1024).toFixed(1)} GB recommended` : ''}${resourceSnapshot.gpu_active_mb != null && resourceSnapshot.gpu_cache_mb != null ? ` · ${(resourceSnapshot.gpu_active_mb / 1024).toFixed(1)} GB active, ${(resourceSnapshot.gpu_cache_mb / 1024).toFixed(1)} GB cached` : ''}`}{resourceSnapshot.sampled_at ? ` · ${new Date(resourceSnapshot.sampled_at).toLocaleTimeString()}` : ''}</small>
    </div>}
    <div className="video-generation-serpentine" style={{ '--pipeline-columns': pipelineColumns } as React.CSSProperties} aria-label="Video generation flow">
      {stageRows.map((row, rowIndex) => <Fragment key={`stage-row-${rowIndex}`}>
        <ol className={`video-generation-steps ${rowIndex % 2 ? 'is-reverse' : ''}`} style={{ '--pipeline-columns': pipelineColumns } as React.CSSProperties} aria-label={`Video generation flow, line ${rowIndex + 1}`}>
          {row.map((step, index) => <li className={`video-generation-step is-${step.status}`} key={step.id}>
            <span className="video-generation-flow-node">
              <i className="video-generation-led" aria-hidden="true" />
              <span className="video-generation-flow-switch" aria-hidden="true"><i /></span>
            </span>
            {rowIndex === 0 && index === 0 && <span className={`video-generation-flow-wire video-generation-flow-start ${step.status === 'complete' || step.status === 'skipped' ? 'is-complete' : step.status === 'active' && running ? 'is-running' : ''}`} role="progressbar" aria-label={`${step.label} progress`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(stageProgress(step))}><i style={{ width: `${stageProgress(step)}%` }} /></span>}
            <span className="video-generation-step-label">{step.label}{step.status === 'skipped' ? ' · Skipped' : ''}{step.status === 'active' && <small className="video-generation-stage-percent">{Math.round(stageProgress(step))}%</small>}{step.id === 'animate_scenes' && animationSubstage && <small className="video-generation-substage">{animationSubstage}</small>}</span>
            {index < row.length - 1 && (() => {
              const target = row[index + 1]
              const targetPercent = stageProgress(target)
              return <span className={`video-generation-flow-wire ${target.status === 'complete' || target.status === 'skipped' ? 'is-complete' : target.status === 'active' && running ? 'is-running' : ''}`} role="progressbar" aria-label={`${target.label} progress`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(targetPercent)}>
                <i style={{ width: `${targetPercent}%` }} />
              </span>
            })()}
          </li>)}
        </ol>
        {rowIndex < stageRows.length - 1 && (() => {
          const target = stageRows[rowIndex + 1][0]
          const targetPercent = stageProgress(target)
          return <span className={`video-generation-row-turn ${rowIndex % 2 ? 'turn-left' : 'turn-right'} ${target.status === 'complete' || target.status === 'skipped' ? 'is-complete' : target.status === 'active' && running ? 'is-running' : ''}`} style={{ '--turn-progress': `${targetPercent}%` } as React.CSSProperties} role="progressbar" aria-label={`${target.label} progress`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(targetPercent)} />
        })()}
      </Fragment>)}
    </div>
    <details className="video-generation-operation-log">
      <summary>Operation log <span>{visibleLog.length}</span></summary>
      {visibleLog.length ? <ol>{visibleLog.map((entry, index) => <li key={`${entry.timestamp || index}-${entry.event}`}>
        <time>{entry.timestamp ? new Date(entry.timestamp).toLocaleTimeString() : '—'}</time>
        <strong>{eventLabel(entry)}</strong>
        {entry.serial_batch_seconds != null && entry.parallel_pair_seconds != null && <span> · Serial batch {entry.serial_batch_seconds}s · Concurrent pair {entry.parallel_pair_seconds}s</span>}
        {entry.serial_estimate_seconds != null && entry.overlap_seconds != null && <span> · Serial estimate {entry.serial_estimate_seconds}s · Overlap {entry.overlap_seconds}s · {entry.overlap_accepted ? 'Retained' : 'Returned to serial'}</span>}
        <span>{entry.progress_percent !== undefined ? `${entry.progress_percent}%` : ''}{entry.frames_completed !== undefined ? ` · ${entry.frames_completed}/${entry.frames_total || '?'} frames` : ''}{entry.transitions_checked !== undefined ? ` · ${entry.transitions_checked} transitions` : ''}{entry.score !== undefined ? ` · score ${entry.score}` : ''}{entry.iteration !== undefined ? ` · attempt ${entry.iteration}` : ''}{entry.error_type ? ` · ${entry.error_type}` : ''}{entry.exit_code !== undefined ? ` · exit ${entry.exit_code}` : ''}{entry.elapsed_seconds !== undefined ? ` · ${formatTime(entry.elapsed_seconds)}` : ''}</span>
      </li>)}</ol> : <p>Detailed operation events will appear here as Tara works.</p>}
    </details>
  </div>
}
