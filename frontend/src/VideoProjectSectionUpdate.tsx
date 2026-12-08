import { useRef, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type StoryPlan = Record<string, unknown>
type VersionOption = { index: number; label: string }

export default function VideoProjectSectionUpdate({ mount }: { mount: HTMLElement }) {
  let exports: Array<{ created_by?: string }> = []
  try {
    const parsed = JSON.parse(mount.dataset.exports || '[]')
    if (Array.isArray(parsed)) exports = parsed
  } catch { /* An invalid manifest leaves section updates unavailable. */ }
  const versions: VersionOption[] = exports.flatMap((item, index) => item.created_by !== 'external' ? [{ index, label: `Version ${index + 1}` }] : [])
  const [version, setVersion] = useState(String(versions[0]?.index ?? 0))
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
    if (planning) return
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
    if (!storyPlan || updating) return
    setUpdating(true)
    setStatus('Preparing the selected section…')
    try {
      const result = await post('/api/video/segments/update', { project_id: mount.dataset.projectId, export_index: Number(version), start, end, prompt, story_plan: storyPlan, story_plan_text_edited: prompt !== planPrompt })
      activeJobId.current = result.job_id; setCancelVisible(true); setCancelling(false)
      void pollJob(result.job_id)
    } catch (error) { setStatus(`Section update could not start. ${error instanceof Error ? error.message : String(error)}`); setUpdating(false) }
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
  return <div className="video-section-update">
    <strong>Update a section</strong>
    <select aria-label="Tara-generated video version" value={version} onChange={(event) => { setVersion(event.target.value); invalidatePlan() }}>
      {versions.map((item) => <option key={item.index} value={item.index}>{item.label}</option>)}
    </select>
    <input type="number" min="0" step="0.1" value={start} aria-label="Section start in seconds" onChange={(event) => { setStart(event.target.value); invalidatePlan() }} />
    <input type="number" min="0.1" max="5" step="0.1" value={end} aria-label="Section end in seconds" onChange={(event) => { setEnd(event.target.value); invalidatePlan() }} />
    <textarea maxLength={4000} placeholder="Describe the change; Tara will write a timed shot and dialogue plan" aria-label="Replacement section brief and generated story plan" value={prompt} onChange={(event) => setPrompt(event.target.value)} />
    <button type="button" className="video-secondary" disabled={planning || updating || cancelling} onClick={plan}>
      {planning ? 'Generating section plan…' : 'Generate section timeline and dialogue with Tara'}
    </button>
    <button type="button" className="video-project-update-section" disabled={!storyPlan || updating || planning} onClick={update}>
      {updating ? 'Preparing section update…' : 'Update selected section'}
    </button>
    {cancelVisible && <button type="button" className="video-project-cancel" disabled={cancelling} onClick={cancel}>
      {cancelling ? 'Cancelling…' : 'Cancel section update'}
    </button>}
    <small role="status" aria-live="polite">{status}</small>
  </div>
}
