(() => {
  const nativeFetch = window.fetch.bind(window)
  const maxInlineBytes = 700_000
  const uploadLimitBytes = 514_000_000
  window.fetch = async (input, init) => {
    const request = input instanceof Request ? new Request(input, init) : new Request(input, init)
    const url = new URL(request.url, window.location.href)
    const parentWindow = window.parent && window.parent !== window ? window.parent : null
    const inlineBridge = parentWindow?.__taraApiRequest
    const uploadBridge = parentWindow?.__taraApiUpload
    if (!inlineBridge || url.origin !== window.location.origin || !url.pathname.startsWith('/api/')) {
      return nativeFetch(input, init)
    }
    const headers = {}
    for (const [key, value] of request.headers) headers[key] = value
    const path = `${url.pathname}${url.search}`
    const requestId = crypto.randomUUID()
    const requestOptions = { requestId, method: request.method, path, headers, signal: request.signal }
    if (!request.body) {
      const response = await inlineBridge({ ...requestOptions, body: '' })
      return toResponse(response)
    }
    const bytes = await request.clone().arrayBuffer()
    if (bytes.byteLength > uploadLimitBytes) {
      return Response.json({ error: 'This upload exceeds Tara’s local size limit.' }, { status: 413 })
    }
    const isMultipart = (headers['content-type'] || '').toLowerCase().startsWith('multipart/form-data')
    let body = ''
    if (!isMultipart && bytes.byteLength <= maxInlineBytes) {
      try {
        body = new TextDecoder('utf-8', { fatal: true }).decode(bytes)
      } catch {
        body = null
      }
    }
    if (body !== null) {
      const response = await inlineBridge({ ...requestOptions, body })
      return toResponse(response)
    }
    if (!uploadBridge) {
      return Response.json({ error: 'The desktop upload bridge is unavailable.' }, { status: 503 })
    }
    const response = await uploadBridge({ ...requestOptions, bytes })
    return toResponse(response)
  }

  function toResponse(response) {
    const headers = new Headers(response.headers || {})
    headers.delete('content-length')
    const body = response.status === 204 || response.status === 304 ? null : response.body
    return new Response(body, { status: response.status, headers })
  }

  const mediaPattern = /^\/api\/(?:media|artifacts)\/.+/i
  const bridgeMediaElement = (element) => {
    if (!(element instanceof HTMLImageElement || element instanceof HTMLVideoElement || element instanceof HTMLAudioElement || element instanceof HTMLSourceElement)) return
    const source = element.getAttribute('src')
    if (!source || !mediaPattern.test(source) || element.dataset.taraDesktopSource === source) return
    const parentWindow = window.parent && window.parent !== window ? window.parent : null
    const request = parentWindow?.__taraApiRequest
    if (!request) return
    const oldObjectUrl = element.dataset.taraDesktopObjectUrl
    if (oldObjectUrl) URL.revokeObjectURL(oldObjectUrl)
    delete element.dataset.taraDesktopObjectUrl
    element.dataset.taraDesktopSource = source
    request({ requestId: crypto.randomUUID(), method: 'GET', path: source, headers: {}, body: '' }).then(async (response) => {
      if (element.getAttribute('src') !== source || response.status < 200 || response.status >= 300) return
      const body = response.body
      // The response Blob is constructed in the parent Tauri window, so
      // `instanceof Blob` is false in this iframe even though it is binary.
      // Copy its bytes into this realm's Blob to avoid rendering the text
      // "[object Blob]" as if it were an image or video.
      const bytes = body && typeof body === 'object' && typeof body.arrayBuffer === 'function'
        ? await body.arrayBuffer()
        : body
      const media = new Blob([bytes], { type: response.headers['content-type'] || 'application/octet-stream' })
      const objectUrl = URL.createObjectURL(media)
      element.dataset.taraDesktopObjectUrl = objectUrl
      element.setAttribute('src', objectUrl)
      if (element instanceof HTMLVideoElement || element instanceof HTMLAudioElement) element.load()
    }).catch(() => {
      delete element.dataset.taraDesktopSource
    })
  }
  const mediaObserver = new MutationObserver((records) => {
    for (const record of records) {
      if (record.type === 'attributes') bridgeMediaElement(record.target)
      for (const added of record.addedNodes) {
        if (!(added instanceof Element)) continue
        bridgeMediaElement(added)
        added.querySelectorAll('img[src],video[src],audio[src],source[src]').forEach(bridgeMediaElement)
      }
    }
  })
  mediaObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['src'], childList: true, subtree: true })
})()
