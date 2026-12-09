import { listen } from '@tauri-apps/api/event'
import { invoke } from '@tauri-apps/api/core'
import { isTauriRuntime } from './isTauriRuntime'

interface LegacyResponse {
  status: number
  headers: Record<string, string>
  body: string | Blob
  body_handle?: string
}

interface LegacyRequest {
  requestId: string
  method: string
  path: string
  headers: Record<string, string>
  body: string
  signal?: AbortSignal
}

interface LegacyUpload {
  requestId: string
  method: string
  path: string
  headers: Record<string, string>
  bytes: ArrayBuffer
  signal?: AbortSignal
}

interface WorkerProgress {
  request_id: string
  sequence: number
  stage: string
  percent: number | null
  message: string
}

declare global {
  interface Window {
    __TAURI_INTERNALS__?: unknown
    __taraApiRequest?: (request: LegacyRequest) => Promise<LegacyResponse>
    __taraApiUpload?: (request: LegacyUpload) => Promise<LegacyResponse>
    __taraCancelRequest?: (requestId: string) => Promise<string>
  }
}

async function withAbort<T>(requestId: string, signal: AbortSignal | undefined, action: () => Promise<T>): Promise<T> {
  const cancel = () => { void invoke('cancel_worker_request', { requestId }).catch(() => undefined) }
  if (signal?.aborted) cancel()
  else signal?.addEventListener('abort', cancel, { once: true })
  try {
    const result = await action()
    if (signal?.aborted) throw new DOMException('The request was cancelled.', 'AbortError')
    return result
  } catch (error) {
    if (signal?.aborted) throw new DOMException('The request was cancelled.', 'AbortError')
    throw error
  } finally {
    signal?.removeEventListener('abort', cancel)
  }
}

async function attachResponseBody(response: LegacyResponse): Promise<LegacyResponse> {
  const handle = response.body_handle
  if (!handle) return response
  const chunks: ArrayBuffer[] = []
  const chunkSize = 256_000
  let offset = 0
  try {
    while (true) {
      const chunk = await invoke<number[]>('legacy_api_body_read', { handle, offset, length: chunkSize })
      if (!chunk.length) break
      chunks.push(Uint8Array.from(chunk).buffer as ArrayBuffer)
      offset += chunk.length
      if (chunk.length < chunkSize) break
    }
    const contentType = response.headers['content-type'] || 'application/octet-stream'
    return { ...response, body: new Blob(chunks, { type: contentType }) }
  } finally {
    await invoke('legacy_api_body_delete', { handle }).catch(() => undefined)
  }
}

if (isTauriRuntime()) {
  window.__taraApiRequest = async ({ requestId, signal, ...request }) =>
    withAbort(requestId, signal, async () =>
      attachResponseBody(await invoke<LegacyResponse>('legacy_api_request', { ...request, requestId })),
    )
  window.__taraApiUpload = async ({ requestId, method, path, headers, bytes, signal }) => {
    void requestId
    const uploadId = await invoke<string>('legacy_api_upload_begin', {
      method,
      path,
      headers,
      totalBytes: bytes.byteLength,
    })
    try {
      const source = new Uint8Array(bytes)
      const chunkSize = 256_000
      for (let offset = 0; offset < source.length; offset += chunkSize) {
        if (signal?.aborted) throw new DOMException('The request was cancelled.', 'AbortError')
        await invoke('legacy_api_upload_chunk', {
          uploadId,
          chunk: Array.from(source.subarray(offset, Math.min(offset + chunkSize, source.length))),
        })
      }
      return await withAbort(uploadId, signal, async () =>
        attachResponseBody(await invoke<LegacyResponse>('legacy_api_upload_finish', { uploadId })),
      )
    } catch (error) {
      await invoke('legacy_api_upload_abort', { uploadId }).catch(() => undefined)
      throw error
    }
  }
  window.__taraCancelRequest = (requestId) => invoke<string>('cancel_worker_request', { requestId })

  const nativeFetch = window.fetch.bind(window)
  const maxInlineBytes = 700_000
  const uploadLimitBytes = 514_000_000
  window.fetch = async (input, init) => {
    const request = new Request(input, init)
    const url = new URL(request.url, window.location.href)
    if (url.origin !== window.location.origin || !url.pathname.startsWith('/api/')) {
      return nativeFetch(input, init)
    }
    const headers: Record<string, string> = {}
    for (const [key, value] of request.headers) headers[key] = value
    const requestOptions = {
      requestId: crypto.randomUUID(),
      method: request.method,
      path: `${url.pathname}${url.search}`,
      headers,
      signal: request.signal,
    }
    if (!request.body) {
      return toFetchResponse(await window.__taraApiRequest!({ ...requestOptions, body: '' }))
    }
    const bytes = await request.clone().arrayBuffer()
    if (bytes.byteLength > uploadLimitBytes) {
      return Response.json({ error: 'This upload exceeds Tara’s local size limit.' }, { status: 413 })
    }
    const isMultipart = (headers['content-type'] || '').toLowerCase().startsWith('multipart/form-data')
    let body: string | null = isMultipart || bytes.byteLength > maxInlineBytes ? null : ''
    if (body !== null) {
      try { body = new TextDecoder('utf-8', { fatal: true }).decode(bytes) }
      catch { body = null }
    }
    const response = body !== null
      ? await window.__taraApiRequest!({ ...requestOptions, body })
      : window.__taraApiUpload
        ? await window.__taraApiUpload({ ...requestOptions, bytes })
        : null
    if (!response) return Response.json({ error: 'The desktop upload bridge is unavailable.' }, { status: 503 })
    return toFetchResponse(response)
  }

  void listen<WorkerProgress>('worker-progress', ({ payload }) => {
    window.dispatchEvent(new CustomEvent('tara-worker-progress', { detail: payload }))
  })
  void listen<string>('worker-request-completed', ({ payload }) => {
    window.dispatchEvent(new CustomEvent('tara-worker-request-completed', { detail: payload }))
  })
}

function toFetchResponse(response: LegacyResponse): Response {
  const headers = new Headers(response.headers || {})
  headers.delete('content-length')
  const body = response.status === 204 || response.status === 304 ? null : response.body
  return new Response(body, { status: response.status, headers })
}
