import { useCallback, useEffect, useRef, useState, type CSSProperties, type DragEventHandler, type MouseEvent, type ReactNode } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'
import { requestTextInput } from './adminRequests'
import { downloadMediaFile, mediaDownloadHref, useMediaObjectUrl } from './useMediaObjectUrl'
import { isTauriRuntime } from './isTauriRuntime'
import { useDismissibleStudioMenus } from './useDismissibleStudioMenus'
import { StoryboardVideoGallery } from './StoryboardImageGallery'
import { useSmartFrame } from './useSmartFrame'

export type MediaItem = {
  id: string
  kind: 'image' | 'video'
  filename: string
  url: string
  thumbnail_url?: string
  width?: number
  height?: number
  aspect_ratio?: string
}

function parseItems(mount: HTMLElement): MediaItem[] {
  try {
    const value = JSON.parse(mount.dataset.items || '[]')
    return Array.isArray(value) ? value : []
  } catch { return [] }
}

export default function VideoMediaGroup({ mount }: { mount: HTMLElement }) {
  useDismissibleStudioMenus(mount)
  const kind = mount.dataset.kind === 'video' ? 'video' : 'image'
  const source = mount.dataset.source === 'generated' ? 'generated' : 'uploaded'
  const [items, setItems] = useState(() => parseItems(mount))
  const [requestedFilename, setRequestedFilename] = useState('')

  useEffect(() => {
    if (kind !== 'video' || source !== 'generated') return
    const doc = mount.ownerDocument
    const onOpen = (event: Event) => {
      const detail = (event as CustomEvent<{ view?: string; section?: string; filename?: string }>).detail
      if (detail?.view === 'library' && detail.section === 'videos' && detail.filename) setRequestedFilename(detail.filename)
    }
    doc.addEventListener('tara:open-video-studio', onOpen)
    return () => doc.removeEventListener('tara:open-video-studio', onOpen)
  }, [mount, kind, source])

  useEffect(() => {
    if (!requestedFilename || !items.some(item => item.filename === requestedFilename)) return
    const button = Array.from(mount.querySelectorAll<HTMLButtonElement>('.studio-media-tile'))
      .find(tile => tile.dataset.filename === requestedFilename)
    if (button) {
      setRequestedFilename('')
      button.scrollIntoView({ block: 'nearest' })
      button.click()
    }
  }, [items, requestedFilename, mount])

  useEffect(() => {
    const update = (event: Event) => {
      const next = (event as CustomEvent<{ items?: MediaItem[] }>).detail?.items
      if (Array.isArray(next)) setItems(next)
    }
    mount.addEventListener('tara:studio-media-group-update', update)
    return () => mount.removeEventListener('tara:studio-media-group-update', update)
  }, [mount])

  useEffect(() => {
    if (source !== 'uploaded') return
    const doc = mount.ownerDocument
    const load = async () => {
      try {
        const response = await fetch(`/api/media?kind=${kind}`, { cache: 'no-store' })
        const result = await response.json()
        if (!response.ok) throw new Error(result.error || `Could not load ${kind}s.`)
        for (const groupSource of ['uploaded', 'generated'] as const) {
          const group = doc.getElementById(kind === 'image'
            ? groupSource === 'uploaded' ? 'studioImagesUploaded' : 'studioImagesGenerated'
            : groupSource === 'uploaded' ? 'studioVideosUploaded' : 'studioVideosGenerated')
          if (group) dispatchBridgeEvent(group, 'tara:studio-media-group-update', { items: result[groupSource] || [] })
        }
      } catch (error) {
        setItems([])
        const generated = doc.getElementById(kind === 'image' ? 'studioImagesGenerated' : 'studioVideosGenerated')
        if (generated) dispatchBridgeEvent(generated, 'tara:studio-media-group-update', { items: [] })
        dispatchBridgeEvent(doc.getElementById('toast') || mount, 'tara:toast-show', { message: error instanceof Error ? error.message : `Could not load ${kind}s.` })
      }
    }
    const onOpen = (event: Event) => {
      const detail = (event as CustomEvent<{ view?: string; section?: string }>).detail
      if (detail?.view === 'library' && detail.section === `${kind}s`) void load()
    }
    const onRefresh = (event: Event) => {
      const requestedKind = (event as CustomEvent<{ kind?: string }>).detail?.kind
      if (requestedKind === kind) void load()
    }
    doc.addEventListener('tara:open-video-studio', onOpen)
    doc.addEventListener('tara:studio-media-refresh-request', onRefresh)
    return () => {
      doc.removeEventListener('tara:open-video-studio', onOpen)
      doc.removeEventListener('tara:studio-media-refresh-request', onRefresh)
    }
  }, [mount, kind, source])

  useEffect(() => {
    if (source !== 'uploaded') return
    const input = mount.ownerDocument.getElementById(kind === 'image' ? 'studioImageUpload' : 'studioVideoUpload')
    if (!(input instanceof mount.ownerDocument.defaultView!.HTMLInputElement)) return
    const upload = async () => {
      const files = Array.from(input.files || [])
      if (!files.length) return
      try {
        for (const file of files) {
          const body = new FormData()
          body.append('file', file, file.name)
          const response = await fetch('/api/media/upload', { method: 'POST', body })
          const result = await response.json()
          if (!response.ok) throw new Error(result.error || `Could not upload ${file.name}.`)
        }
        dispatchBridgeEvent(mount.ownerDocument, 'tara:studio-media-refresh-request', { kind })
        dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: `${files.length} ${kind === 'image' ? 'image' : 'video'}${files.length === 1 ? '' : 's'} uploaded.` })
      } catch (error) {
        dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: error instanceof Error ? error.message : String(error) })
      } finally { input.value = '' }
    }
    input.addEventListener('change', upload)
    return () => input.removeEventListener('change', upload)
  }, [mount, kind, source])

  const request = async (name: string, item?: MediaItem, action?: string, mediaUrl?: string) => {
    if (name === 'tara:studio-media-open' && item) {
      if (!mediaUrl) return
      const doc = mount.ownerDocument
      const viewer = doc.createElement('div')
      viewer.className = 'studio-original-viewer'
      const media = doc.createElement(item.kind === 'video' ? 'video' : 'img')
      media.src = mediaUrl
      media.className = 'studio-original-media'
      if (item.kind === 'video') { (media as HTMLVideoElement).controls = true; (media as HTMLVideoElement).playsInline = true; (media as HTMLVideoElement).preload = 'metadata' }
      else { (media as HTMLImageElement).alt = item.filename; media.addEventListener('click', event => event.stopPropagation()) }
      viewer.append(media)
      const close = doc.createElement('button')
      close.type = 'button'; close.className = 'studio-original-close'; close.textContent = 'Close'; close.setAttribute('aria-label', 'Close full-size media')
      close.addEventListener('click', () => dispatchBridgeEvent(doc, 'tara:media-lightbox-close'))
      viewer.append(close)
      dispatchBridgeEvent(doc, 'tara:media-lightbox-open', { content: viewer })
      return
    }
    if (name === 'tara:studio-media-action' && item) {
      try {
        if (action === 'rename') {
          const filename = await requestTextInput(mount.ownerDocument, 'New filename (keep the file extension):', item.filename)
          if (!filename || filename === item.filename) return
          const response = await fetch(`/api/media/${encodeURIComponent(item.id)}/rename`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ filename }) })
          const result = await response.json()
          if (!response.ok) throw new Error(result.error || 'Could not rename media.')
          dispatchBridgeEvent(mount.ownerDocument, 'tara:studio-media-refresh-request', { kind })
        } else if (action === 'trash') {
          const response = await fetch(`/api/media/${encodeURIComponent(item.id)}/trash`, { method: 'POST' })
          const result = await response.json()
          if (!response.ok) throw new Error(result.error || 'Could not move media to the Temporary Bin.')
          setItems(current => current.filter(entry => entry.id !== item.id))
          dispatchBridgeEvent(mount.ownerDocument, 'tara:studio-media-refresh-request', { kind })
        }
      } catch (error) {
        dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: error instanceof Error ? error.message : String(error) })
      }
      return
    }
    dispatchBridgeEvent(mount.ownerDocument, name, { item, action })
  }
  const upload = () => mount.ownerDocument.getElementById(kind === 'image' ? 'studioImageUpload' : 'studioVideoUpload')?.click()

  return <>
    {source === 'uploaded' && <button type="button" className="studio-upload-tile" aria-label={`Upload ${kind === 'image' ? 'an image' : 'a video'}`} title={`Upload ${kind === 'image' ? 'an image' : 'a video'}`} onClick={upload}>
      <span>+</span><small>Upload</small>
    </button>}
    {items.map((item) => <MediaCard key={item.id} item={{ ...item, kind }} onOpen={(mediaUrl) => request('tara:studio-media-open', item, undefined, mediaUrl)} onAction={(action) => request('tara:studio-media-action', item, action)} />)}
    {!items.length && <p className="studio-library-empty">{source === 'uploaded' ? `No uploaded ${kind === 'image' ? 'images' : 'videos'} yet.` : `No generated ${kind === 'image' ? 'images' : 'videos'} yet.`}</p>}
    {kind === 'video' && source === 'generated' && <StoryboardVideoGallery />}
  </>
}

export function MediaCard({ item, onOpen, onAction, extraMenu, onDragStart, smartFrame = false }: {
  item: MediaItem; onOpen: (mediaUrl?: string) => void; onAction: (action: string) => void
  videoShape?: boolean; smartFrame?: boolean; extraMenu?: ReactNode; onDragStart?: DragEventHandler<HTMLDivElement>
}) {
  const [loadOriginal, setLoadOriginal] = useState(false)
  const [openPending, setOpenPending] = useState(false)
  const tile = useRef<HTMLButtonElement>(null)
  const [inView, setInView] = useState(false)
  const [previewError, setPreviewError] = useState('')
  const [retry, setRetry] = useState(0)
  const handlePreviewError = useCallback((message: string) => setPreviewError(message), [])
  useEffect(() => {
    const element = tile.current
    const Observer = element?.ownerDocument.defaultView?.IntersectionObserver
    if (!element || !Observer) { setInView(true); return }
    const observer = new Observer(entries => {
      if (entries.some(entry => entry.isIntersecting)) {
        setInView(true)
        observer.disconnect()
      }
    }, { rootMargin: '600px' })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  useEffect(() => { setPreviewError('') }, [item.thumbnail_url, item.url])
  const [dimensions, setDimensions] = useState({ width: item.width || 0, height: item.height || 0 })
  const ratio = dimensions.width && dimensions.height ? dimensions.width / dimensions.height : item.aspect_ratio === '9:16' ? 9/16 : 16/9
  const shape = ratio < 0.8 ? 'portrait' : ratio > 1.3 ? 'landscape' : 'square'
  const frameAspect = shape === 'portrait' ? '9:16' : shape === 'square' ? '1:1' : '16:9'
  const position = useSmartFrame('media', item.id, frameAspect, smartFrame && item.kind === 'image' && inView)
  // Cards always preview the thumbnail when one exists (it preserves the
  // aspect ratio); the original loads lazily only when opened.
  const previewSource = item.thumbnail_url || (item.kind === 'image' ? item.url : undefined)
  const thumbnailUrl = useMediaObjectUrl(previewSource, inView, handlePreviewError, retry)
  const originalUrl = useMediaObjectUrl(item.url, loadOriginal) || (!item.thumbnail_url && item.kind === 'image' ? thumbnailUrl : undefined)
  const style = { '--media-ratio': shape === 'portrait' ? '9 / 16' : shape === 'square' ? '1 / 1' : '16 / 9' } as CSSProperties
  const className = `studio-media-card studio-media-${shape}`
  const action = (event: MouseEvent, name: string) => {
    event.stopPropagation()
    event.currentTarget.closest('details')?.removeAttribute('open')
    onAction(name)
  }
  const open = () => {
    if (previewError) {
      setPreviewError(''); setRetry(n => n + 1)
      return
    }
    if (originalUrl) onOpen(originalUrl)
    else { setOpenPending(true); setLoadOriginal(true) }
  }
  useEffect(() => {
    if (!openPending || !originalUrl) return
    setOpenPending(false)
    onOpen(originalUrl)
  }, [openPending, originalUrl, onOpen])
  const download = (event: MouseEvent<HTMLAnchorElement>) => {
    if (!isTauriRuntime()) return
    event.preventDefault()
    const doc = event.currentTarget.ownerDocument
    const source = `${item.url}${item.url.includes('?') ? '&' : '?'}download=1`
    void downloadMediaFile(doc, source, item.filename).catch(error => {
      dispatchBridgeEvent(doc.getElementById('toast') || doc, 'tara:toast-show', { message: error instanceof Error ? error.message : String(error) })
    })
  }

  return <div className={className} draggable={Boolean(onDragStart)} onDragStart={onDragStart}>
    <button ref={tile} type="button" data-filename={item.filename} className={`studio-media-tile ${item.kind === 'image' ? 'studio-image-tile' : 'studio-video-tile'}`} style={style} title={previewError ? `Retry loading ${item.filename}` : `Open ${item.filename}`} aria-label={previewError ? `Retry loading ${item.filename}` : `Open ${item.kind} ${item.filename}`} onClick={open}>
      {item.kind === 'image' || item.thumbnail_url
        ? thumbnailUrl ? <img src={thumbnailUrl} alt={item.kind === 'image' ? item.filename : ''} loading="lazy" style={smartFrame && item.kind === 'image' ? { objectFit: 'cover', objectPosition: position } : undefined} onError={() => setPreviewError('Image could not be displayed.')} onLoad={(event) => setDimensions({ width: event.currentTarget.naturalWidth, height: event.currentTarget.naturalHeight })} /> : <span className="studio-video-placeholder" aria-label={previewError ? 'Image failed to load' : 'Loading media'}>{previewError ? 'Retry' : '…'}</span>
        : <span className="studio-video-placeholder">▶</span>}
      <span className="studio-media-name">{item.filename}</span>
    </button>
    <details className="studio-card-menu">
      <summary title="More actions" aria-label={`More actions for ${item.filename}`}>⋮</summary>
      <div className="studio-media-actions" onClick={(event) => event.stopPropagation()}>
        {extraMenu}
        <button type="button" onClick={(event) => action(event, 'rename')}>Rename</button>
        <a href={mediaDownloadHref(originalUrl, item.url)} download={item.filename} onClick={(event) => { event.currentTarget.closest('details')?.removeAttribute('open'); download(event) }}>Download</a>
        <button type="button" onClick={(event) => action(event, 'trash')}>Move to Bin</button>
      </div>
    </details>
  </div>
}
