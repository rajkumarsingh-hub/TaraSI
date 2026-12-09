import { Blob as NodeBlob } from 'node:buffer'
import { afterEach, describe, expect, it, vi } from 'vitest'
import bridgeScript from '../../public/legacy-api-bridge.js?raw'

const originalFetch = window.fetch
const originalParent = window.parent
const originalUuid = Object.getOwnPropertyDescriptor(window.crypto, 'randomUUID')
const originalCreateObjectUrl = Object.getOwnPropertyDescriptor(URL, 'createObjectURL')
const originalMediaLoad = HTMLMediaElement.prototype.load

afterEach(() => {
  document.body.replaceChildren()
  window.fetch = originalFetch
  Object.defineProperty(window, 'parent', { configurable: true, value: originalParent })
  if (originalUuid) Object.defineProperty(window.crypto, 'randomUUID', originalUuid)
  else delete (window.crypto as Partial<Crypto>).randomUUID
  if (originalCreateObjectUrl) Object.defineProperty(URL, 'createObjectURL', originalCreateObjectUrl)
  else delete (URL as unknown as { createObjectURL?: unknown }).createObjectURL
  HTMLMediaElement.prototype.load = originalMediaLoad
  vi.restoreAllMocks()
})

describe('desktop media URL bridge', () => {
  it('fetches image and video bytes with valid IPC request ids', async () => {
    const requestIds = ['a3c64717-50af-45e8-9490-64c2ae2cf31a', 'b105db22-c333-409e-8cb2-34d5df60fbda']
    Object.defineProperty(window.crypto, 'randomUUID', { configurable: true, value: vi.fn(() => requestIds.shift()!) })
    let requestNumber = 0
    const request = vi.fn(async ({ path }: { path: string }) => {
      const contentType = requestNumber++ === 0 ? 'image/jpeg' : 'video/mp4'
      return { status: 200, headers: { 'content-type': contentType }, body: new NodeBlob([path], { type: contentType }) }
    })
    Object.defineProperty(window, 'parent', { configurable: true, value: { __taraApiRequest: request } })
    const createObjectUrl = vi.fn().mockReturnValueOnce('blob:tara-image-preview').mockReturnValueOnce('blob:tara-video-preview')
    Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: createObjectUrl })
    HTMLMediaElement.prototype.load = vi.fn()

    window.eval(bridgeScript)
    const image = document.createElement('img')
    image.src = '/api/media/0123456789abcdef0123456789abcdef/content?thumbnail=1'
    const video = document.createElement('video')
    video.src = '/api/media/abcdef0123456789abcdef0123456789/content?thumbnail=1'
    document.body.append(image, video)

    await vi.waitFor(() => {
      expect(image.dataset.taraDesktopObjectUrl).toBe('blob:tara-image-preview')
      expect(video.dataset.taraDesktopObjectUrl).toBe('blob:tara-video-preview')
    })
    expect(request).toHaveBeenNthCalledWith(1, expect.objectContaining({
      requestId: 'a3c64717-50af-45e8-9490-64c2ae2cf31a', method: 'GET',
      path: '/api/media/0123456789abcdef0123456789abcdef/content?thumbnail=1', body: '',
    }))
    expect(request).toHaveBeenNthCalledWith(2, expect.objectContaining({
      requestId: 'b105db22-c333-409e-8cb2-34d5df60fbda', method: 'GET',
      path: '/api/media/abcdef0123456789abcdef0123456789/content?thumbnail=1', body: '',
    }))
    expect(image.src).toBe('blob:tara-image-preview')
    expect(video.src).toBe('blob:tara-video-preview')
    expect(createObjectUrl).toHaveBeenCalledTimes(2)
    const imagePreview = createObjectUrl.mock.calls[0][0] as Blob
    const videoPreview = createObjectUrl.mock.calls[1][0] as Blob
    expect(imagePreview.type).toBe('image/jpeg')
    expect(videoPreview.type).toBe('video/mp4')
    expect(await imagePreview.text()).toBe('/api/media/0123456789abcdef0123456789abcdef/content?thumbnail=1')
    expect(await videoPreview.text()).toBe('/api/media/abcdef0123456789abcdef0123456789/content?thumbnail=1')
  })
})
