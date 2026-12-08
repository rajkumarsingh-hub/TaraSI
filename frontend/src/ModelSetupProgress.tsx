import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'
import { refreshDiscovery } from './modelDiscovery'

type ProgressState = {
  job_id: string
  model_name: string
  kind: string
  status: string
  phase: string
  progress: string
  progress_percent: number
  resumable: boolean
} | null
type Props = { mount: HTMLElement; initialState: ProgressState }
const phases = [['preflight', 'Check device'], ['download', 'Download'], ['verify', 'Verify'], ['configure', 'Configure'], ['ready', 'Ready']]

export default function ModelSetupProgress({ mount, initialState }: Props) {
  const [state, setState] = useState(initialState)
  const [pending, setPending] = useState('')
  const [error, setError] = useState('')
  useEffect(() => {
    mount.hidden = !initialState
    const sync = (event: Event) => {
      const active = (event as CustomEvent<{ active: ProgressState }>).detail?.active ?? null
      mount.hidden = !active
      setState(active)
      setPending('')
      setError('')
    }
    const result = (event: Event) => {
      const detail = (event as CustomEvent<{ error?: string }>).detail
      setError(detail?.error || '')
      setPending('')
    }
    mount.addEventListener('tara:model-setup-progress-state', sync)
    mount.addEventListener('tara:model-setup-progress-result', result)
    return () => {
      mount.removeEventListener('tara:model-setup-progress-state', sync)
      mount.removeEventListener('tara:model-setup-progress-result', result)
    }
  }, [mount])

  const shouldPoll = Boolean(state && ['queued', 'running', 'cancelling'].includes(state.status))
  useEffect(() => {
    if (!state || !shouldPoll) return
    let finished = false
    const poll = async () => {
      try {
        const response = await fetch(`/api/models/install/${encodeURIComponent(state.job_id)}`, { cache: 'no-store' })
        const job = await response.json()
        if (!response.ok) throw new Error(job.error || 'Could not check model setup progress.')
        const next: ProgressState = {
          job_id: job.job_id, model_name: job.model_name, kind: job.kind, status: job.status,
          phase: job.phase, progress: job.progress, progress_percent: Math.max(0, Math.min(100, Number(job.progress_percent || 0))),
          resumable: Boolean(job.resumable),
        }
        setState(next)
        setPending((current) => current === 'resume' ? '' : current)
        setError('')
        if (!['queued', 'running', 'cancelling'].includes(next.status) && !finished) {
          finished = true
          setPending('')
          if (next.status === 'complete') dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', {
            message: next.kind === 'ollama_uninstall' ? `${next.model_name} removed.` : `${next.model_name} is ready to use in Tara now.`,
          })
          else if (next.status === 'failed') dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: `${next.model_name} operation could not be completed. ${next.progress}` })
          await refreshDiscovery(mount.ownerDocument).catch(() => {})
          dispatchBridgeEvent(mount.ownerDocument, 'tara:settings-refresh-request')
        }
      } catch (error) {
        setError(error instanceof Error ? error.message : 'Could not check model setup progress.')
      }
    }
    void poll()
    const timer = window.setInterval(() => { if (!finished) void poll() }, 2500)
    return () => window.clearInterval(timer)
  }, [mount, state?.job_id, shouldPoll])

  const request = async (action: 'cancel' | 'resume') => {
    if (!state) return
    setPending(action)
    setError('')
    try {
      const response = await fetch(`/api/models/install/${encodeURIComponent(state.job_id)}/${action}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || `Could not ${action} model setup.`)
      setState((current) => current ? { ...current, ...result, status: action === 'cancel' ? 'cancelling' : result.status || 'queued', progress: action === 'cancel' ? 'Cancellation requested…' : result.progress || 'Resuming download…' } : current)
      if (action === 'resume') dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: 'Resuming from the retained partial download.' })
    } catch (error) {
      setError(error instanceof Error ? error.message : `Could not ${action} model setup.`)
      setPending('')
    }
  }

  if (!state) return null
  const percent = Math.max(0, Math.min(100, Number(state.progress_percent || 0)))
  const currentIndex = phases.findIndex(([id]) => id === state.phase)
  const note = state.status === 'complete'
    ? state.kind === 'ollama_uninstall' ? 'Model removed.' : 'Model is configured and ready now; no Tara or system restart is needed.'
    : state.status === 'interrupted'
      ? state.kind === 'ollama_uninstall' ? 'Tara restarted during removal. Check the installed model list before trying removal again.' : 'The transfer was checkpointed. Resume continues using Ollama’s retained partial files.'
      : state.progress
  return <>
    <strong>{state.kind === 'ollama_uninstall' ? `Removing ${state.model_name}` : `Preparing ${state.model_name}`}</strong>
    <span className="model-progress-percent">{percent}%</span>
    <progress max={100} value={percent} aria-label={`${state.model_name} setup progress`} />
    <ol className="model-setup-pipeline">
      {phases.map(([id, label], index) => <li key={id} className={percent === 100 || index < currentIndex ? 'is-done' : index === currentIndex ? 'is-current' : ''}>{label}</li>)}
    </ol>
    <p>{pending === 'cancel' ? 'Cancellation requested…' : pending === 'resume' ? 'Resuming…' : note}</p>
    {error && <p role="alert">{error}</p>}
    {['queued', 'running'].includes(state.status) && state.kind !== 'ollama_uninstall' && <button type="button" className="memory-close" disabled={Boolean(pending)} onClick={() => void request('cancel')}>{pending === 'cancel' ? 'Cancelling…' : 'Cancel download'}</button>}
    {state.resumable && ['interrupted', 'failed', 'cancelled'].includes(state.status) && <button type="button" className="memory-close" disabled={Boolean(pending)} onClick={() => void request('resume')}>{pending === 'resume' ? 'Resuming…' : 'Resume download'}</button>}
  </>
}
