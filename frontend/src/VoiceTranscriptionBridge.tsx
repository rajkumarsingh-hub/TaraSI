import { useEffect } from 'react'
import { BrowserVoiceCaptureProvider, type VoiceCaptureProvider } from './voice/VoiceCaptureProvider'

type Result = { transcript: string; user_id?: string }
type RequestDetail = { blob?: Blob; resolve?: (result: Result) => void; reject?: (error: Error) => void }
type VoiceTurnDetail = { kind?: 'voice' | 'interrupt' | 'enrollment'; blob?: Blob; jobId?: string; conversationId?: string; handsFree?: boolean; profileId?: string; language?: string; token?: string; resolve?: (result: Record<string, unknown>) => void; reject?: (error: Error) => void }

/** Injectable transport boundary between browser capture and Tara's speech APIs. */
export interface SpeechRequestProvider {
  request(url: string, init: RequestInit): Promise<Response>
}

export const browserSpeechRequestProvider: SpeechRequestProvider = {
  request: (url, init) => fetch(url, init),
}

export default function VoiceTranscriptionBridge({
  mount,
  speechProvider = browserSpeechRequestProvider,
  captureProvider,
}: {
  mount: HTMLElement
  speechProvider?: SpeechRequestProvider
  captureProvider?: VoiceCaptureProvider
}) {
  useEffect(() => {
    const capture = captureProvider || new BrowserVoiceCaptureProvider(mount)
    capture.attach()
    const transcribe = async (event: Event) => {
      event.stopImmediatePropagation()
      const detail = (event as CustomEvent<RequestDetail>).detail
      if (!detail?.blob) { detail?.reject?.(new Error('No voice recording was provided.')); return }
      try {
        const response = await speechProvider.request('/api/transcribe', { method: 'POST', headers: { 'Content-Type': detail.blob.type || 'audio/webm' }, body: detail.blob })
        const result = await response.json()
        if (!response.ok) throw new Error(result.error || 'Transcription failed.')
        detail.resolve?.(result)
      } catch (error) {
        detail.reject?.(error instanceof Error ? error : new Error(String(error)))
      }
    }
    const submitVoiceTurn = async (event: Event) => {
      event.stopImmediatePropagation()
      const detail = (event as CustomEvent<VoiceTurnDetail>).detail
      if (!detail?.blob) { detail?.reject?.(new Error('No voice recording was provided.')); return }
      const url = detail.kind === 'enrollment'
        ? `/api/voice/enrollment/sample?profile_id=${encodeURIComponent(detail.profileId || '')}&language=${encodeURIComponent(detail.language || '')}&token=${encodeURIComponent(detail.token || '')}`
        : detail.kind === 'interrupt'
        ? `/api/interrupt-voice?job_id=${encodeURIComponent(detail.jobId || '')}&conversation_id=${encodeURIComponent(detail.conversationId || '')}`
        : `/api/voice?conversation_id=${encodeURIComponent(detail.conversationId || '')}`
      try {
        const response = await speechProvider.request(url, { method: 'POST', headers: { 'Content-Type': detail.blob.type || 'audio/webm', ...(detail.kind === 'enrollment' ? {} : { 'X-Tara-Hands-Free': String(Boolean(detail.handsFree)) }) }, body: detail.blob })
        const result = await response.json()
        detail.resolve?.({ ...result, _responseOk: response.ok, _responseError: result.error || '' })
      } catch (error) { detail.reject?.(error instanceof Error ? error : new Error(String(error))) }
    }
    mount.ownerDocument.addEventListener('tara:voice-transcription-request', transcribe)
    mount.ownerDocument.addEventListener('tara:voice-turn-request', submitVoiceTurn)
    return () => {
      mount.ownerDocument.removeEventListener('tara:voice-transcription-request', transcribe)
      mount.ownerDocument.removeEventListener('tara:voice-turn-request', submitVoiceTurn)
      capture.dispose()
    }
  }, [mount, speechProvider, captureProvider])
  return null
}
