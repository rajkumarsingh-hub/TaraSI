import { useEffect } from 'react'

export default function ChatJobPoller({ mount }: { mount: HTMLElement }) {
  useEffect(() => {
    const doc = mount.ownerDocument
    const poll = async (event: Event) => {
      event.stopImmediatePropagation()
      const detail = (event as CustomEvent<{ jobId?: string; cursor?: number; resolve?: (data: unknown) => void; reject?: (error: Error) => void }>).detail
      try {
        const response = await fetch(`/api/jobs/${encodeURIComponent(detail?.jobId || '')}?cursor=${Number(detail?.cursor || 0)}`, { cache: 'no-store' })
        const data = await response.json()
        if (!response.ok) throw new Error(data.error || 'Lost the connection to Tara.')
        detail?.resolve?.(data)
      } catch (error) { detail?.reject?.(error instanceof Error ? error : new Error(String(error))) }
    }
    const startTurn = async (event: Event) => {
      event.stopImmediatePropagation()
      const detail = (event as CustomEvent<{ payload?: unknown; resolve?: (data: unknown) => void; reject?: (error: Error & { status?: number; data?: unknown }) => void }>).detail
      try {
        const response = await fetch('/api/turn', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(detail?.payload) })
        const data = await response.json()
        if (!response.ok) {
          const error = new Error(data.error || 'The request could not be completed.') as Error & { status?: number; data?: unknown }
          error.status = response.status
          error.data = data
          throw error
        }
        detail?.resolve?.(data)
      } catch (error) { detail?.reject?.(error instanceof Error ? error as Error & { status?: number; data?: unknown } : new Error(String(error))) }
    }
    doc.addEventListener('tara:chat-job-poll-request', poll)
    doc.addEventListener('tara:chat-turn-start-request', startTurn)
    mount.dataset.reactChatJobPoller = 'true'
    return () => {
      doc.removeEventListener('tara:chat-job-poll-request', poll)
      doc.removeEventListener('tara:chat-turn-start-request', startTurn)
      delete mount.dataset.reactChatJobPoller
    }
  }, [mount])
  return null
}
