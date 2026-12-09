import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { invoke } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'
import { Blob as NodeBlob } from 'node:buffer'

vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn() }))
vi.mock('@tauri-apps/api/event', () => ({ listen: vi.fn(async () => () => {}) }))

const originalFetch = window.fetch
const requestId = '7c57a48a-e3cc-47ee-9087-f870316d10af'
let nativeFetch: ReturnType<typeof vi.fn>
const sameOrigin = (path: string) => new URL(path, window.location.href).href

beforeEach(async () => {
  vi.resetModules()
  vi.stubGlobal('Blob', NodeBlob)
  nativeFetch = vi.fn(async () => new Response('native response'))
  window.fetch = nativeFetch as unknown as typeof window.fetch
  Object.defineProperty(window, '__TAURI_INTERNALS__', { configurable: true, value: {} })
  Object.defineProperty(window.crypto, 'randomUUID', { configurable: true, value: vi.fn(() => requestId) })
  vi.mocked(invoke).mockReset()
  vi.mocked(listen).mockReset()
  await import('../../src/tauriBridge')
})

afterEach(() => {
  window.fetch = originalFetch
  delete (window as Window & { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__
  delete (window as Window & { __taraApiRequest?: unknown }).__taraApiRequest
  delete (window as Window & { __taraApiUpload?: unknown }).__taraApiUpload
  delete (window as Window & { __taraCancelRequest?: unknown }).__taraCancelRequest
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('Tauri fetch bridge', () => {
  it('maps same-origin API requests to validated IPC arguments and JSON responses', async () => {
    vi.mocked(invoke).mockResolvedValue({
      status: 200,
      headers: { 'content-type': 'application/json', 'content-length': '16' },
      body: JSON.stringify({ ok: true }),
    } as never)

    const response = await window.fetch(sameOrigin('/api/conversations?limit=5'), {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-tara-admin-password': 'secret' },
      body: JSON.stringify({ title: 'A chat' }),
    })

    expect(invoke).toHaveBeenCalledOnce()
    expect(invoke).toHaveBeenCalledWith('legacy_api_request', expect.objectContaining({
      requestId,
      method: 'POST',
      path: '/api/conversations?limit=5',
      body: JSON.stringify({ title: 'A chat' }),
      headers: expect.objectContaining({ 'content-type': 'application/json', 'x-tara-admin-password': 'secret' }),
    }))
    expect(response.status).toBe(200)
    expect(response.headers.has('content-length')).toBe(false)
    expect(await response.json()).toEqual({ ok: true })
  })

  it('reads bounded binary response chunks and deletes the temporary response handle', async () => {
    const firstChunk = new Array(256_000).fill(65)
    vi.mocked(invoke).mockImplementation(async (command, args) => {
      if (command === 'legacy_api_request') {
        return { status: 200, headers: { 'content-type': 'video/mp4' }, body: '', body_handle: 'a'.repeat(32) } as never
      }
      if (command === 'legacy_api_body_read' && (args as { offset: number }).offset === 0) return firstChunk as never
      if (command === 'legacy_api_body_read') return [66, 67] as never
      return undefined as never
    })

    const response = await window.fetch(sameOrigin('/api/media/clip/content'))
    const blob = await response.blob()
    const bytes = new Uint8Array(await blob.arrayBuffer())
    expect(blob.type).toBe('video/mp4')
    expect(bytes).toHaveLength(256_002)
    expect(bytes[0]).toBe(65)
    expect(Array.from(bytes.slice(-2))).toEqual([66, 67])
    expect(invoke).toHaveBeenNthCalledWith(2, 'legacy_api_body_read', { handle: 'a'.repeat(32), offset: 0, length: 256_000 })
    expect(invoke).toHaveBeenNthCalledWith(3, 'legacy_api_body_read', { handle: 'a'.repeat(32), offset: 256_000, length: 256_000 })
    expect(invoke).toHaveBeenLastCalledWith('legacy_api_body_delete', { handle: 'a'.repeat(32) })
  })

  it('deletes a binary response handle even when a chunk read rejects', async () => {
    vi.mocked(invoke).mockImplementation(async (command) => {
      if (command === 'legacy_api_request') return { status: 200, headers: {}, body: '', body_handle: 'b'.repeat(32) } as never
      if (command === 'legacy_api_body_read') throw new Error('temporary response unavailable')
      return undefined as never
    })

    await expect(window.fetch(sameOrigin('/api/media/clip/content'))).rejects.toThrow('temporary response unavailable')
    expect(invoke).toHaveBeenLastCalledWith('legacy_api_body_delete', { handle: 'b'.repeat(32) })
  })

  it('sends multipart uploads in bounded chunks and finishes the upload', async () => {
    vi.mocked(invoke).mockImplementation(async (command, args) => {
      if (command === 'legacy_api_upload_begin') return 'upload-1' as never
      if (command === 'legacy_api_upload_finish') return {
        status: 201,
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ uploaded: true }),
      } as never
      return undefined as never
    })
    const uploadInit = { method: 'POST', headers: { 'content-type': 'multipart/form-data; boundary=test-boundary' }, body: 'x'.repeat(530_000) }
    expect(new Request(sameOrigin('/api/media/upload'), uploadInit).headers.get('content-type')).toContain('multipart/form-data')
    const response = await window.fetch(sameOrigin('/api/media/upload'), {
      method: 'POST', headers: { 'content-type': 'multipart/form-data; boundary=test-boundary' }, body: 'x'.repeat(530_000),
    })
    expect(response.status).toBe(201)
    expect(await response.json()).toEqual({ uploaded: true })
    const begin = vi.mocked(invoke).mock.calls.find(([command]) => command === 'legacy_api_upload_begin')
    expect(begin?.[1]).toMatchObject({ method: 'POST', path: '/api/media/upload', totalBytes: expect.any(Number) })
    const chunks = vi.mocked(invoke).mock.calls
      .filter(([command]) => command === 'legacy_api_upload_chunk')
      .map(([, args]) => (args as { chunk: number[] }).chunk)
    expect(chunks.length).toBeGreaterThan(2)
    expect(chunks.map(chunk => chunk.length)).toEqual([256_000, 256_000, expect.any(Number)])
    expect(chunks.at(-1)!.length).toBeLessThan(256_000)
    expect(chunks.flat().length).toBe((begin?.[1] as { totalBytes: number }).totalBytes)
    expect(vi.mocked(invoke).mock.calls.at(-1)?.[0]).toBe('legacy_api_upload_finish')
  })

  it('routes oversized and non-UTF8 request bodies through chunk upload', async () => {
    let uploadNumber = 0
    vi.mocked(invoke).mockImplementation(async (command) => {
      if (command === 'legacy_api_upload_begin') return `upload-${++uploadNumber}` as never
      if (command === 'legacy_api_upload_finish') return { status: 204, headers: {}, body: '' } as never
      return undefined as never
    })

    const large = await window.fetch(sameOrigin('/api/media/upload'), {
      method: 'POST', headers: { 'content-type': 'application/octet-stream' }, body: 'x'.repeat(700_001),
    })
    expect(large.status).toBe(204)
    expect(vi.mocked(invoke)).toHaveBeenCalledWith('legacy_api_upload_begin', expect.objectContaining({ totalBytes: 700_001 }))

    const binaryBody = new Blob([new Uint8Array([0xff, 0xfe])], { type: 'application/octet-stream' })
    const binary = await window.fetch(sameOrigin('/api/media/upload'), {
      method: 'POST', headers: { 'content-type': 'application/octet-stream' }, body: binaryBody,
    })
    expect(binary.status).toBe(204)
    expect(vi.mocked(invoke)).toHaveBeenCalledWith('legacy_api_upload_chunk', { uploadId: 'upload-2', chunk: [255, 254] })
    expect(uploadNumber).toBe(2)
  })

  it('aborts staged uploads if cancellation arrives between chunks', async () => {
    const controller = new AbortController()
    vi.mocked(invoke).mockImplementation(async (command) => {
      if (command === 'legacy_api_upload_begin') return 'upload-2' as never
      if (command === 'legacy_api_upload_chunk') { controller.abort(); return undefined as never }
      return undefined as never
    })
    await expect(window.fetch(sameOrigin('/api/media/upload'), {
      method: 'POST', headers: { 'content-type': 'multipart/form-data; boundary=test-boundary' },
      body: 'x'.repeat(530_000), signal: controller.signal,
    }))
      .rejects.toMatchObject({ name: 'AbortError' })
    expect(invoke).toHaveBeenCalledWith('legacy_api_upload_abort', { uploadId: 'upload-2' })
    expect(invoke).not.toHaveBeenCalledWith('legacy_api_upload_finish', expect.anything())
  })

  it('passes through external origins and same-origin non-API resources', async () => {
    const remote = await window.fetch('https://example.com/image.png')
    const localAssetUrl = sameOrigin('/assets/app.css')
    const localAsset = await window.fetch(localAssetUrl)
    expect(await remote.text()).toBe('native response')
    expect(await localAsset.text()).toBe('native response')
    expect(nativeFetch).toHaveBeenNthCalledWith(1, 'https://example.com/image.png', undefined)
    expect(nativeFetch).toHaveBeenNthCalledWith(2, localAssetUrl, undefined)
    expect(invoke).not.toHaveBeenCalled()
  })

  it('forwards worker progress and completion events to the webview window', () => {
    const progressHandler = vi.fn()
    const completeHandler = vi.fn()
    window.addEventListener('tara-worker-progress', progressHandler)
    window.addEventListener('tara-worker-request-completed', completeHandler)
    const progressRegistration = vi.mocked(listen).mock.calls.find(([event]) => event === 'worker-progress')
    const completionRegistration = vi.mocked(listen).mock.calls.find(([event]) => event === 'worker-request-completed')
    const progressCallback = progressRegistration?.[1] as ((event: { payload: unknown }) => void) | undefined
    const completionCallback = completionRegistration?.[1] as ((event: { payload: unknown }) => void) | undefined
    const progress = { request_id: 'request-1', sequence: 2, stage: 'rendering', percent: 50, message: 'Half done' }
    progressCallback?.({ payload: progress })
    completionCallback?.({ payload: 'request-1' })

    expect(progressHandler).toHaveBeenCalledWith(expect.objectContaining({ detail: progress }))
    expect(completeHandler).toHaveBeenCalledWith(expect.objectContaining({ detail: 'request-1' }))
    window.removeEventListener('tara-worker-progress', progressHandler)
    window.removeEventListener('tara-worker-request-completed', completeHandler)
  })

  it('returns an explicit error when the multipart upload bridge is unavailable', async () => {
    delete (window as Window & { __taraApiUpload?: unknown }).__taraApiUpload
    const response = await window.fetch(sameOrigin('/api/media/upload'), {
      method: 'POST', headers: { 'content-type': 'multipart/form-data; boundary=test-boundary' }, body: 'upload bytes',
    })
    expect(response.status).toBe(503)
    expect(await response.json()).toMatchObject({ error: expect.stringContaining('bridge is unavailable') })
    expect(invoke).not.toHaveBeenCalled()
  })

  it('rejects oversized bodies before IPC and keeps ordinary aborts connected to the worker cancel command', async () => {
    const clone = vi.spyOn(Request.prototype, 'clone').mockReturnValue({
      arrayBuffer: async () => ({ byteLength: 514_000_001 }) as unknown as ArrayBuffer,
    } as Request)
    const oversized = await window.fetch(sameOrigin('/api/media/upload'), { method: 'POST', body: 'x' })
    expect(oversized.status).toBe(413)
    expect(await oversized.json()).toMatchObject({ error: expect.stringContaining('size limit') })
    expect(invoke).not.toHaveBeenCalled()
    clone.mockRestore()

    let finishRequest!: (value: unknown) => void
    vi.mocked(invoke).mockImplementation((command) => {
      if (command === 'legacy_api_request') return new Promise(resolve => { finishRequest = resolve }) as never
      return Promise.resolve('cancelled') as never
    })
    const controller = new AbortController()
    const pending = window.fetch(sameOrigin('/api/health'), { signal: controller.signal })
    controller.abort()
    expect(invoke).toHaveBeenCalledWith('cancel_worker_request', { requestId })
    finishRequest({ status: 200, headers: {}, body: '{}' })
    await expect(pending).rejects.toMatchObject({ name: 'AbortError' })
  })
})
