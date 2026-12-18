import { useSyncExternalStore } from 'react'

const listeners = new Set<() => void>()
const activities = new Map<string, number>()
const videoJobs = new Set<string>()
let revision = 0
const notify = () => { revision++; listeners.forEach(listener => listener()) }
const subscribe = (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener) } }

export function useStudioActivityUpdates(): void {
  useSyncExternalStore(subscribe, () => revision)
}
export function isStudioWorking(id: string): boolean { return Boolean(activities.get(id)) }

export function beginStudioActivity(id: string): () => void {
  if (!id) return () => {}
  activities.set(id, (activities.get(id) || 0) + 1)
  notify()
  let ended = false
  return () => {
    if (ended) return
    ended = true
    const count = (activities.get(id) || 1) - 1
    if (count) activities.set(id, count)
    else activities.delete(id)
    notify()
  }
}

// Keep tracking when the user switches conversations or leaves Video Studio.
export function trackVideoActivity(conversationId: string, jobId: string): void {
  if (!conversationId || !jobId || videoJobs.has(jobId)) return
  videoJobs.add(jobId)
  const end = beginStudioActivity(conversationId)
  const poll = async () => {
    let failures = 0
    try {
      for (;;) {
        await new Promise(resolve => window.setTimeout(resolve, 2000))
        try {
          const response = await fetch('/api/video/jobs/' + encodeURIComponent(jobId), { cache: 'no-store' })
          if (response.status === 404 && ++failures >= 3) break
          if (!response.ok) continue
          const job = await response.json()
          failures = 0
          if (!['queued', 'running', 'cancelling', 'finalizing', 'prepared'].includes(job.status)) break
        } catch { /* The local worker may be restarting. */ }
      }
    } finally {
      videoJobs.delete(jobId)
      end()
    }
  }
  void poll()
}
