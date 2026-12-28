import { useEffect } from 'react'
import { apiGet, apiPost, type ChatJobResponse, type TurnStartResponse } from './apiTypes'

export default function ChatJobPoller({ mount }: { mount: HTMLElement }) {
  useEffect(() => {
    const doc = mount.ownerDocument
    const poll = async (event: Event) => {
      event.stopImmediatePropagation()
      const detail = (event as CustomEvent<{ jobId?: string; cursor?: number; resolve?: (data: unknown) => void; reject?: (error: Error) => void }>).detail
      try {
        const data = await apiGet<ChatJobResponse>(`/api/jobs/${encodeURIComponent(detail?.jobId || '')}?cursor=${Number(detail?.cursor || 0)}`, 'Lost the connection to Tara.')
        detail?.resolve?.(data)
      } catch (error) { detail?.reject?.(error instanceof Error ? error : new Error(String(error))) }
    }
    const startTurn = async (event: Event) => {
      event.stopImmediatePropagation()
      const detail = (event as CustomEvent<{ payload?: unknown; resolve?: (data: unknown) => void; reject?: (error: Error & { status?: number; data?: unknown }) => void }>).detail
      try {
        // ApiError carries .status and .data, as the hand-rolled error did.
        const data = await apiPost<TurnStartResponse>('/api/turn', detail?.payload)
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
