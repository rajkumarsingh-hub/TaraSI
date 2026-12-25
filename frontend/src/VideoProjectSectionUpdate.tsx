import { useEffect, useRef, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type StoryPlan = Record<string, unknown>
type VersionOption = { index: number; label: string }
type SectionExport = { created_by?: string; quality_review?: { unapproved_timestamps?: Array<{ start_seconds: number; end_seconds: number }>; adjusted_timestamps?: Array<{ start_seconds: number; end_seconds: number }> } }

export default function VideoProjectSectionUpdate({ mount, onUpdated, exportsData, locked = false }: { mount: HTMLElement; onUpdated?: () => void; exportsData?: SectionExport[]; locked?: boolean }) {
  let exports: SectionExport[] = []
  try {
    const parsed = JSON.parse(mount.dataset.exports || '[]')
    if (Array.isArray(parsed)) exports = parsed
  } catch { /* An invalid manifest leaves section updates unavailable. */ }
  if (exportsData) exports = exportsData
  const versions: VersionOption[] = exports.flatMap((item, index) => item.created_by !== 'external' ? [{ index, label: `Version ${index + 1}` }] : [])
  const [version, setVersion] = useState(String(versions.at(-1)?.index ?? 0))
  const [start, setStart] = useState('0')
  const [end, setEnd] = useState('2')
  const [prompt, setPrompt] = useState('')
  const [planning, setPlanning] = useState(false)
  const [updating, setUpdating] = useState(false)
  const [cancelling, setCancelling] = useState(false)
  const [cancelVisible, setCancelVisible] = useState(false)
  const [storyPlan, setStoryPlan] = useState<StoryPlan | null>(null)
  const [planPrompt, setPlanPrompt] = useState('')
  const [status, setStatus] = useState('Creates a new version and preserves the original. Select a section up to 5 seconds.')
  const activeJobId = useRef('')
  const lastVersionIndex = versions.at(-1)?.index
  useEffect(() => {
    if (lastVersionIndex !== undefined) setVersion(String(lastVersionIndex))
  }, [lastVersionIndex])
  const post = async (url: string, body: unknown) => {
    const response = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    const result = await response.json()
    if (!response.ok) throw new Error(result.error || 'The video request could not be completed.')
    return result
  }
  const pollJob = async (jobId: string) => {
    while (true) {
      await new Promise(resolve => window.setTimeout(resolve, 1500))
      let job: Record<string, any>
      try {
        const response = await fetch(`/api/video/jobs/${encodeURIComponent(jobId)}`, { cache: 'no-store' })
        job = await response.json()
        if (!response.ok) throw new Error(job.error || 'Could not read section update status.')
      } catch (error) { setStatus(`Update status unavailable. ${error instanceof Error ? error.message : String(error)} Retrying…`); continue }
      setStatus(String(job.progress || 'Updating the selected video section locally…'))
      if (job.status === 'complete') {
        setStatus(`Section update completed: ${job.output_path || job.progress || 'Video saved.'}`)
        setUpdating(false); setCancelVisible(false); setCancelling(false); activeJobId.current = ''
        dispatchBridgeEvent(mount.ownerDocument, 'tara:video-projects-refresh-request')
        onUpdated?.()
        return
      }
      if (job.status === 'failed' || job.status === 'cancelled') {
        setStatus(job.status === 'failed' ? `Section update failed. ${job.progress || ''}` : job.progress || 'Section update cancelled.')
        setUpdating(false); setCancelVisible(false); setCancelling(false); activeJobId.current = ''
        if (job.status === 'cancelled') dispatchBridgeEvent(mount.ownerDocument, 'tara:video-projects-refresh-request')
        return
      }
    }
  }
  const invalidatePlan = () => { setStoryPlan(null); setPlanPrompt(''); setStatus('Generate a new section plan for the selected version and time range.') }
  const plan = async () => {
    if (planning || locked) return
    setPlanning(true)
    setStatus('Tara is creating a timed section plan with dialogue and the saved character designs…')
    try {
      const result = await post('/api/video/segments/prompt', { project_id: mount.dataset.projectId, export_index: Number(version), start, end, prompt })
      setPrompt(result.prompt || ''); setPlanPrompt(result.prompt || ''); setStoryPlan(result.story_plan || null)
      setStatus('Tara’s section plan is ready. Review it, then update the selected section.')
    } catch (error) { setStatus(`Tara could not generate the section plan. ${error instanceof Error ? error.message : String(error)}`) }
    finally { setPlanning(false) }
  }
  const update = async () => {
    if (!storyPlan || updating || locked) return
    setUpdating(true)
    setStatus('Preparing the selected section…')
    try {
      const result = await post('/api/video/segments/update', { project_id: mount.dataset.projectId, export_index: Number(version), start, end, prompt, story_plan: storyPlan, story_plan_text_edited: prompt !== planPrompt })
      activeJobId.current = result.job_id; setCancelVisible(true); setCancelling(false)
      void pollJob(result.job_id)
    } catch (error) { setStatus(`Section update could not start. ${error instanceof Error ? error.message : String(error)}`); setUpdating(false) }
  }
  const reviewSaved = async () => {
    if (updating || planning || locked) return
    setUpdating(true)
    setStatus('Reviewing the saved video against its finalized prompt and settings…')
    try {
      const result = await post('/api/video/segments/update', { project_id: mount.dataset.projectId, export_index: Number(version), review_only: true })
      activeJobId.current = result.job_id; setCancelVisible(true); setCancelling(false)
      void pollJob(result.job_id)
    } catch (error) { setStatus(`Review could not start. ${error instanceof Error ? error.message : String(error)}`); setUpdating(false) }
  }
  const cancel = async () => {
    if (cancelling) return
    setCancelling(true)
    if (!activeJobId.current) { setCancelling(false); return }
    setStatus('Cancellation requested. Tara is stopping the section update…')
    try { await post(`/api/video/jobs/${encodeURIComponent(activeJobId.current)}/cancel`, {}) }
    catch (error) { setStatus(`Could not cancel section update. ${error instanceof Error ? error.message : String(error)}`); setCancelling(false) }
  }

  if (!versions.length) return null
  const quality = exports[Number(version)]?.quality_review
  const flagged = quality?.unapproved_timestamps || []
  const adjusted = quality?.adjusted_timestamps || []
  const selectRange = (range: { start_seconds: number; end_seconds: number }) => {
    setStart(range.start_seconds.toFixed(2))
    setEnd(Math.min(range.end_seconds, range.start_seconds + 5).toFixed(2))
    setPrompt('Repair the flagged section using the saved story, cast, setting and visual direction. Preserve continuity with neighboring shots.')
    invalidatePlan()
  }
  return <div className="video-section-update">
    <strong>Update a section</strong>
    <select aria-label="Tara-generated video version" value={version} onChange={(event) => { setVersion(event.target.value); invalidatePlan() }}>
      {versions.map((item) => <option key={item.index} value={item.index}>{item.label}</option>)}
    </select>
    <button type="button" className="video-secondary" disabled={locked || planning || updating || cancelling} onClick={reviewSaved}>Review and repair version</button>
    <input type="number" min="0" step="0.1" value={start} aria-label="Section start in seconds" onChange={(event) => { setStart(event.target.value); invalidatePlan() }} />
    <input type="number" min="0.1" step="0.1" value={end} aria-label="Section end in seconds" onChange={(event) => { setEnd(event.target.value); invalidatePlan() }} />
    {(flagged.length > 0 || adjusted.length > 0) && <details style={{ gridColumn: '1 / -1' }}>
      <summary>{flagged.length} unapproved ranges · {adjusted.length} adjusted ranges</summary>
      <div style={{ maxHeight: 180, overflowY: 'auto' }}>
        {flagged.map((range, index) => <button type="button" className="video-secondary" key={`flag-${index}`} onClick={() => selectRange(range)}>Repair {range.start_seconds.toFixed(2)}–{range.end_seconds.toFixed(2)}s</button>)}
        {adjusted.map((range, index) => <button type="button" className="video-secondary" key={`adjust-${index}`} onClick={() => selectRange(range)}>Adjusted {range.start_seconds.toFixed(2)}–{range.end_seconds.toFixed(2)}s</button>)}
      </div>
    </details>}
    <textarea maxLength={4000} placeholder="Describe the change; Tara will write a timed shot and dialogue plan" aria-label="Replacement section brief and generated story plan" value={prompt} onChange={(event) => setPrompt(event.target.value)} />
    <button type="button" className="video-secondary" disabled={locked || planning || updating || cancelling} onClick={plan}>
      {planning ? 'Generating section plan…' : 'Generate section timeline and dialogue with Tara'}
    </button>
    <button type="button" className="video-project-update-section" disabled={locked || !storyPlan || updating || planning} onClick={update}>
      {updating ? 'Preparing section update…' : 'Update selected section'}
    </button>
    {cancelVisible && <button type="button" className="video-project-cancel" disabled={cancelling} onClick={cancel}>
      {cancelling ? 'Cancelling…' : 'Cancel section update'}
    </button>}
    <small role="status" aria-live="polite">{status}</small>
  </div>
}
