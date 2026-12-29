import { useEffect, useState } from 'react'
import { invoke } from '@tauri-apps/api/core'
import { dispatchBridgeEvent } from './bridgeEvent'
import { isTauriRuntime } from './isTauriRuntime'

const liveUrls = new Map<string, number>()
// Desktop media responses cross the native bridge in chunks. Limit concurrent
// transfers so opening a large library cannot stall the bridge.
let activeTransfers = 0
const waitingTransfers: Array<() => void> = []

async function withMediaTransfer<T>(signal: AbortSignal, transfer: () => Promise<T>): Promise<T> {
  await new Promise<void>((resolve, reject) => {
    if (signal.aborted) { reject(new DOMException('Cancelled', 'AbortError')); return }
    const start = () => {
      signal.removeEventListener('abort', cancel)
      activeTransfers++
      resolve()
    }
    const cancel = () => {
      const index = waitingTransfers.indexOf(start)
      if (index >= 0) waitingTransfers.splice(index, 1)
      reject(new DOMException('Cancelled', 'AbortError'))
    }
    if (activeTransfers < 4) start()
    else {
      waitingTransfers.push(start)
      signal.addEventListener('abort', cancel, { once: true })
    }
  })
  try {
    if (signal.aborted) throw new DOMException('Cancelled', 'AbortError')
    return await transfer()
  } finally {
    activeTransfers--
    waitingTransfers.shift()?.()
  }
}

function base64FromBytes(bytes: Uint8Array): string {
  let binary = ''
  const chunkSize = 0x8000
  for (let offset = 0; offset < bytes.length; offset += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + chunkSize))
  }
  return btoa(binary)
}

export function createMediaObjectUrl(blob: Blob): string {
  const url = URL.createObjectURL(blob)
  liveUrls.set(url, 1)
  return url
}

export function retainMediaObjectUrl(url: string): void {
  if (liveUrls.has(url)) liveUrls.set(url, (liveUrls.get(url) || 0) + 1)
}

export function releaseMediaObjectUrl(url: string): void {
  const references = liveUrls.get(url)
  if (references === undefined) return
  if (references > 1) { liveUrls.set(url, references - 1); return }
  liveUrls.delete(url)
  URL.revokeObjectURL(url)
}

export function mediaDownloadHref(resolvedUrl: string | undefined, sourceUrl?: string): string | undefined {
  // A loaded blob original downloads directly; otherwise link to the source
  // with download=1 so Download works before the original has been opened
  // (in Tauri the click handler intercepts and streams it instead).
  if (resolvedUrl?.startsWith('blob:')) return resolvedUrl
  const target = sourceUrl || resolvedUrl
  if (!target) return undefined
  return `${target}${target.includes('?') ? '&' : '?'}download=1`
}

export async function downloadMediaFile(doc: Document, source: string, filename?: string): Promise<void> {
  const response = await fetch(source)
  if (!response.ok) {
    let message = `Could not download media (${response.status}).`
    try { const body = await response.clone().json(); if (body.error) message = body.error } catch { /* media bodies are usually binary */ }
    throw new Error(message)
  }
  if (isTauriRuntime(doc.defaultView)) {
    const started = await invoke<{ cancelled?: boolean; transfer_id?: string }>('begin_media_download', { filename: filename || 'media' })
    if (started.cancelled || !started.transfer_id) {
      await response.body?.cancel()
      return
    }
    try {
      const reader = response.body?.getReader()
      if (!reader) throw new Error('The media download stream is unavailable.')
      let complete = false
      while (!complete) {
        const part = await reader.read()
        complete = part.done
        if (!part.value) continue
        const chunkSize = 1024 * 1024
        for (let offset = 0; offset < part.value.length; offset += chunkSize) {
          const chunk = part.value.subarray(offset, Math.min(offset + chunkSize, part.value.length))
          await invoke('write_media_download_chunk', { transferId: started.transfer_id, contentBase64: base64FromBytes(chunk) })
        }
      }
      const result = await invoke<{ saved?: boolean; path?: string }>('finish_media_download', { transferId: started.transfer_id })
      dispatchBridgeEvent(doc.getElementById('toast') || doc, 'tara:toast-show', { message: `Media saved${result.path ? ` to ${result.path}` : ''}.` })
    } catch (error) {
      await invoke('cancel_media_download', { transferId: started.transfer_id }).catch(() => undefined)
      throw error
    }
    return
  }
  const url = createMediaObjectUrl(await response.blob())
  const link = doc.createElement('a')
  link.href = url
  link.download = filename || 'media'
  link.click()
  doc.defaultView?.setTimeout(() => releaseMediaObjectUrl(url), 1000)
}

/** Resolve API media through the desktop fetch bridge before assigning it to a native media element. */
export function useMediaObjectUrl(source?: string, enabled = true, onError?: (message: string) => void, retry = 0): string | undefined {
  const isDesktop = isTauriRuntime()
  const [resolved, setResolved] = useState<string | undefined>(() => isDesktop || !enabled ? undefined : source)

  useEffect(() => {
    if (!source) { setResolved(undefined); return }
    if (!enabled) { setResolved(undefined); return }
    if (!isDesktop) { setResolved(source); return }

    const controller = new AbortController()
    let objectUrl: string | undefined
    setResolved(undefined)
    void withMediaTransfer(controller.signal, async () => {
      const response = await fetch(source, { signal: controller.signal })
      if (!response.ok) {
        let message = `Could not load media (${response.status}).`
        try { const body = await response.clone().json(); if (body.error) message = body.error } catch { /* media bodies are usually binary */ }
        throw new Error(message)
      }
      return response.blob()
    }).then(blob => {
      if (controller.signal.aborted) return
      objectUrl = createMediaObjectUrl(blob)
      setResolved(objectUrl)
    }).catch(error => {
      if (controller.signal.aborted || (error instanceof Error && error.name === 'AbortError')) return
      onError?.(error instanceof Error ? error.message : 'Could not load media.')
      const doc = typeof document === 'undefined' ? null : document
      if (doc) dispatchBridgeEvent(doc.getElementById('toast') || doc, 'tara:toast-show', {
        message: error instanceof Error ? error.message : 'Could not load media.',
      })
    })
    return () => {
      controller.abort()
      if (objectUrl) releaseMediaObjectUrl(objectUrl)
    }
  }, [source, isDesktop, enabled, onError, retry])

  return resolved
}
