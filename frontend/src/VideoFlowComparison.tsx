import { useEffect, useRef, useState } from 'react'
import { invoke } from '@tauri-apps/api/core'

type Run = {
  version: number; mode: 'current' | 'parallel'; fingerprint: string | null; model_id: string | null
  scene_execution: string | null; quality: string | null; continuity_score: number | null; prompt_score: number | null
  unapproved_count: number | null
  metrics: { total_seconds?: number; prepare_seconds?: number; render_seconds?: number; review_seconds?: number; export_seconds?: number;
    resources?: { sample_count?: number; min_available_mb?: number; peak_worker_rss_mb?: number; peak_renderer_rss_mb?: number } } | null
}

const seconds = (value?: number) => typeof value === 'number' ? `${value.toFixed(1)} s` : '—'
const memory = (value?: number) => typeof value === 'number' ? `${(value / 1024).toFixed(2)} GB` : '—'

type Mode = 'current' | 'parallel'

async function videoRequest(path: string, init?: RequestInit): Promise<Record<string, any>> {
  const response = await fetch(path, { cache: 'no-store', ...init })
  const body = await response.json()
  if (!response.ok) throw new Error(body.error || 'The comparison request failed.')
  return body
}

export default function VideoFlowComparison({ projectId, revision, onRunningChange, onVersionSaved, onJobStarted }: {
  projectId: string; revision: number; onRunningChange?: (running: boolean) => void; onVersionSaved?: () => void; onJobStarted?: (id: string) => void
}) {
  const [runs, setRuns] = useState<Run[]>([])
  const [error, setError] = useState('')
  const [stage, setStage] = useState('')
  const [running, setRunning] = useState(false)
  const live = useRef(true)
  const stop = useRef(false)
  const activeJob = useRef('')
  const callbacks = useRef({ onRunningChange, onVersionSaved, onJobStarted })
  callbacks.current = { onRunningChange, onVersionSaved, onJobStarted }
  useEffect(() => {
    live.current = true
    return () => { live.current = false; stop.current = true; callbacks.current.onRunningChange?.(false) }
  }, [projectId])

  const cancel = async () => {
    stop.current = true
    setStage('Stopping comparison…')
    if (activeJob.current) {
      try { await videoRequest(`/api/video/jobs/${encodeURIComponent(activeJob.current)}/cancel`, { method: 'POST' }) }
      catch (reason) { if (live.current) setError(reason instanceof Error ? reason.message : 'Could not cancel the active job.') }
    }
  }

  const runBoth = async () => {
    if (running) return
    stop.current = false
    setRunning(true); callbacks.current.onRunningChange?.(true); setError('')
    let succeeded = false
    try {
      for (const mode of ['current', 'parallel'] as Mode[]) {
        if (stop.current || !live.current) break
        const name = mode === 'current' ? 'Current flow' : 'Parallel flow'
        setStage(`Starting ${name}…`)
        const started = await videoRequest('/api/video/generate', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ project_id: projectId, execution_mode: mode, comparison: true }),
        })
        if (typeof started.job_id !== 'string') throw new Error('Tara did not return a video job.')
        activeJob.current = started.job_id
        callbacks.current.onJobStarted?.(started.job_id)
        if (stop.current) {
          try { await videoRequest(`/api/video/jobs/${encodeURIComponent(activeJob.current)}/cancel`, { method: 'POST' }) }
          catch { setError('Cancellation could not be confirmed. The active job may continue.') }
        }
        while (live.current) {
          await new Promise(resolve => window.setTimeout(resolve, 1500))
          if (!live.current) break
          let job: Record<string, any>
          try {
            job = await videoRequest(`/api/video/jobs/${encodeURIComponent(activeJob.current)}`)
          } catch {
            setStage(`${name}: retrying status…`)
            continue
          }
          if (job.status === 'complete') {
            activeJob.current = ''
            callbacks.current.onVersionSaved?.()
            break
          }
          if (job.status === 'failed' || job.status === 'cancelled' || job.status === 'interrupted') {
            activeJob.current = ''
            throw new Error(job.progress || `${name} stopped.`)
          }
          setStage(`${name}: ${job.progress || 'Generating…'}`)
        }
      }
      if (live.current && !stop.current) {
        const result = await invoke<{ runs: Run[] }>('video_flow_comparison', { projectId })
        if (live.current) {
          setRuns(result.runs)
          const a = [...result.runs].reverse().find(r => r.mode === 'current')
          const b = [...result.runs].reverse().find(r => r.mode === 'parallel')
          if (!a?.fingerprint || a.fingerprint !== b?.fingerprint || a.model_id !== b?.model_id) {
            setError('The latest runs do not have matching inputs and model. Their results cannot be compared.')
          } else succeeded = true
        }
      }
    } catch (reason) {
      if (live.current && !stop.current) setError(
        (reason instanceof Error ? reason.message : 'The comparison stopped.') +
        (activeJob.current ? ' The active video job may still be running; check Video Studio.' : ''))
    } finally {
      if (live.current) {
        setStage(stop.current ? 'Comparison stopped.' : succeeded ? 'Comparison finished.' : 'Comparison did not finish.')
        setRunning(false); callbacks.current.onRunningChange?.(false)
      }
    }
  }
  useEffect(() => {
    let active = true
    if (!projectId) return
    void invoke<{ runs: Run[] }>('video_flow_comparison', { projectId }).then(result => {
      if (active) { setRuns(result.runs); setError('') }
    }).catch(() => { if (active) setError('Comparison data is unavailable.') })
    return () => { active = false }
  }, [projectId, revision])
  const latest = [...runs].reverse()
  const current = latest.find(run => run.mode === 'current' && run.fingerprint && run.metrics?.total_seconds != null
    && latest.some(other => other.mode === 'parallel' && other.fingerprint === run.fingerprint && other.metrics?.total_seconds != null))
  const parallel = current && latest.find(run => run.mode === 'parallel' && run.fingerprint === current.fingerprint && run.metrics?.total_seconds != null)
  const pair = current && parallel ? [current, parallel] : []
  const base = current?.metrics?.total_seconds
  const other = parallel?.metrics?.total_seconds
  return <section className="cat-video-card">
    <h3>Flow comparison</h3>
    <p>Run both flows in sequence on this saved sample using LTX-2.5. Each output is saved separately. Scene scheduling requires a successful qualification. Leaving this page stops the comparison after the active job.</p>
    {running
      ? <button type="button" className="cat-video-secondary" onClick={() => void cancel()}>Cancel comparison</button>
      : <button type="button" className="cat-video-secondary" onClick={() => void runBoth()}>Run both flows</button>}
    {stage && <p role="status">{stage}</p>}
    {error && <p>{error}</p>}
    {!pair.length ? <p>{runs.some(r => r.mode === 'current' && r.fingerprint) && runs.some(r => r.mode === 'parallel' && r.fingerprint)
      ? 'The recorded inputs or models differ. Generate both flows from the same saved sample with LTX-2.5.'
      : 'Generate both flows from the same short project to compare matching runs. Older exports may lack comparison data.'}</p> : <>
      <p>{base && other != null ? `Parallel wall time: ${Math.abs((base - other) / base * 100).toFixed(1)}% ${other <= base ? 'shorter' : 'longer'}` : 'Timing unavailable'} · Versions {current?.version} and {parallel?.version}</p>
      <div style={{ overflowX: 'auto' }}><table style={{ width: '100%', textAlign: 'left' }}>
        <thead><tr><th>Measure</th><th>Current</th><th>Parallel</th></tr></thead>
        <tbody>
          {([
            ['Execution', (r: Run) => r.scene_execution === 'qualified_scenes' ? 'Scene scheduling' : 'Full clip'],
            ['Total', (r: Run) => seconds(r.metrics?.total_seconds)],
            ['Prepare', (r: Run) => seconds(r.metrics?.prepare_seconds)],
            ['Render', (r: Run) => seconds(r.metrics?.render_seconds)],
            ['Review and retakes', (r: Run) => seconds(r.metrics?.review_seconds)],
            ['Export', (r: Run) => seconds(r.metrics?.export_seconds)],
            ['Peak worker RSS', (r: Run) => memory(r.metrics?.resources?.peak_worker_rss_mb)],
            ['Peak renderer RSS', (r: Run) => memory(r.metrics?.resources?.peak_renderer_rss_mb)],
            ['Minimum available memory', (r: Run) => memory(r.metrics?.resources?.min_available_mb)],
            ['Resource samples', (r: Run) => r.metrics?.resources?.sample_count ?? '—'],
            ['Quality status', (r: Run) => r.quality ?? '—'],
            ['Continuity score', (r: Run) => r.continuity_score ?? '—'],
            ['Prompt match', (r: Run) => r.prompt_score ?? '—'],
            ['Unapproved ranges', (r: Run) => r.unapproved_count ?? '—'],
          ] as Array<[string, (run: Run) => string | number]>).map(([label, value]) => <tr key={label}>
            <th>{label}</th>{pair.map(run => <td key={run.mode}>{value(run)}</td>)}
          </tr>)}
        </tbody>
      </table></div>
      <small>Times are observed wall times. Memory samples are approximate; GPU memory is unavailable. Review scores are model estimates. A Parallel flow run can use full clip rendering when scene qualification is unavailable.</small>
    </>}
  </section>
}
