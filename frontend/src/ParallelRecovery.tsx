import { useEffect, useState } from 'react'
import { invoke } from '@tauri-apps/api/core'

type RecoveryRun = { run_id: string; owners: Array<{ owner_id: string; status: string }> }

export default function ParallelRecovery({ projectId, onStarted }: {
  projectId: string
  onStarted: (jobId: string) => void
}) {
  const [runs, setRuns] = useState<RecoveryRun[]>([])
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    setRuns([]); setConfirmed(false); setError('')
    if (projectId) void invoke<{ runs: RecoveryRun[] }>('parallel_recovery_status', { projectId })
      .then(result => { if (active) setRuns(result.runs) }).catch(() => undefined)
    return () => { active = false }
  }, [projectId])
  if (!runs.length) return null
  const recover = async (runId: string) => {
    if (!confirmed || busy) return
    setBusy(true); setError('')
    try {
      const job = await invoke<{ job_id: string }>('recover_parallel_run', {
        projectId, runId, confirmedStopped: true,
      })
      setRuns(current => current.filter(run => run.run_id !== runId))
      setConfirmed(false)
      onStarted(job.job_id)
    } catch (reason) {
      setError(typeof reason === 'string' ? reason : 'Recovery could not start.')
    } finally { setBusy(false) }
  }
  return <section className="cat-video-card">
    <h3>Interrupted parallel run</h3>
    <p>Recovery reuses verified completed outputs and retries unfinished tasks. Close the previous Tara worker and any render processes first.</p>
    <label><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />
      {' '}I confirm the previous worker and its render processes have stopped.</label>
    {runs.map(run => <button key={run.run_id} type="button" className="cat-video-secondary"
      disabled={!confirmed || busy} onClick={() => void recover(run.run_id)}>
      Recover run {run.run_id.slice(0, 8)}
    </button>)}
    {error && <p role="alert">{error}</p>}
  </section>
}
