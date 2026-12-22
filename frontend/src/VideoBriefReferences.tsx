import { useRef, useState, type CSSProperties } from 'react'
import { useMediaObjectUrl } from './useMediaObjectUrl'

type Kind = 'image' | 'video'
type Media = { id: string; filename: string; url?: string; thumbnail_url?: string; aspect_ratio?: string; width?: number; height?: number }

function ReferenceTile({ item, kind, selected, disabled, onSelect }: {
  item: Media; kind: Kind; selected: boolean; disabled: boolean; onSelect: () => void
}) {
  const preview = useMediaObjectUrl(item.thumbnail_url || (kind === 'image' ? item.url : undefined))
  const portrait = kind === 'image' && item.width && item.height ? item.height > item.width : item.aspect_ratio === '9:16'
  const ratio = kind === 'image' && item.width && item.height ? `${item.width} / ${item.height}` : portrait ? '9 / 16' : '16 / 9'
  return <div className={`studio-media-card ${portrait ? 'studio-media-portrait' : 'studio-media-landscape'}`}>
    <button type="button" className={`studio-media-tile ${kind === 'image' ? 'studio-image-tile' : 'studio-video-tile'}`}
      style={{ '--media-ratio': ratio } as CSSProperties} aria-pressed={selected} disabled={disabled}
      title={item.filename} aria-label={`Select ${kind} ${item.filename}`} onClick={onSelect}>
      {preview ? <img src={preview} alt="" loading="lazy" /> : <span className="studio-video-placeholder">{kind === 'video' ? '▶' : '…'}</span>}
      <span className="studio-media-name">{item.filename}</span>
    </button>
  </div>
}

export default function VideoBriefReferences({ imageIds, videoIds, disabled, onImages, onVideos, onBusy, sceneFrame = false }: {
  imageIds: string[]; videoIds: string[]; disabled: boolean
  onImages: (ids: string[]) => void; onVideos: (ids: string[], aspect?: string) => void; onBusy: (busy: boolean) => void
  sceneFrame?: boolean
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const [kind, setKind] = useState<Kind>('image')
  const [items, setItems] = useState<Record<Kind, Media[]>>({ image: [], video: [] })
  const [loading, setLoading] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [error, setError] = useState('')
  const limit = sceneFrame ? 8 : 5
  const load = async () => {
    setLoading(true); setError('')
    try {
      const results = await Promise.all((['image', 'video'] as const).map(async type => {
        const response = await fetch(`/api/media?kind=${type}`, { cache: 'no-store' })
        const result = await response.json()
        if (!response.ok) throw new Error(result.error || 'Could not load reference media.')
        return [...(result.uploaded || []), ...(result.generated || [])] as Media[]
      }))
      setItems({ image: results[0], video: results[1] })
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not load reference media.') }
    finally { setLoading(false) }
  }
  const open = () => {
    setKind(sceneFrame ? 'image' : 'video')
    dialog.current?.showModal()
    void load()
  }
  const select = (item: Media, type: Kind) => {
    const ids = type === 'image' ? imageIds : videoIds
    const next = ids.includes(item.id) ? ids.filter(id => id !== item.id) : [...ids, item.id].slice(0, limit)
    if (type === 'image') onImages(next)
    else onVideos(next, item.aspect_ratio)
  }
  const upload = async (file: File) => {
    const type = kind
    setUploading(true); onBusy(true); setError('')
    try {
      const body = new FormData(); body.append('file', file, file.name)
      const response = await fetch('/api/media/upload', { method: 'POST', body })
      const result = await response.json()
      if (!response.ok || !result.media) throw new Error(result.error || 'Upload failed.')
      if (result.media.kind !== type) throw new Error('Choose a file matching the selected tab.')
      setItems(current => ({ ...current, [type]: [result.media, ...current[type]] }))
      select(result.media, type)
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Upload failed.') }
    finally { setUploading(false); onBusy(false); if (input.current) input.current.value = '' }
  }
  return <>
    <div className="cat-brief-reference-actions">
      <button type="button" className="cat-brief-add" aria-label={sceneFrame ? 'Choose kitchen scene frame' : 'Add reference images or videos'} title={sceneFrame ? 'Choose kitchen scene frame' : 'Add reference images or videos'} disabled={disabled} onClick={open}>+</button>
      {sceneFrame && <small>Kitchen frames in scene order</small>}
      {(['image', 'video'] as const).flatMap(type => (type === 'image' ? imageIds : videoIds).map((id, index) =>
        <span key={id}>{items[type].find(item => item.id === id)?.filename || `${type} ${index + 1}`}
          <button type="button" aria-label={`Remove reference ${type} ${index + 1}`} onClick={() => {
            if (type === 'image') onImages(imageIds.filter(value => value !== id))
            else onVideos(videoIds.filter(value => value !== id))
          }}>×</button></span>))}
    </div>
    <dialog ref={dialog} className="cat-brief-reference-dialog" aria-labelledby="cat-reference-title" onCancel={event => { if (uploading) event.preventDefault() }}>
      <header><h2 id="cat-reference-title">Reference media</h2><button type="button" aria-label="Close reference media" disabled={uploading} onClick={() => dialog.current?.close()}>×</button></header>
      <div className="cat-reference-body">
        {!sceneFrame && <div className="cat-reference-tabs" role="tablist" aria-label="Reference type" aria-orientation="vertical">
          {(['image', 'video'] as const).map(type => <button type="button" key={type} role="tab" aria-selected={kind === type} disabled={uploading} onClick={() => { setKind(type); setError('') }}>{type === 'image' ? 'Images' : 'Videos'}</button>)}
        </div>}
        <div className="cat-reference-grid studio-gallery-grid" role="tabpanel" aria-label={kind === 'image' ? 'Images' : 'Videos'}>
          {loading ? <p>Loading media…</p> : items[kind].length ? items[kind].map(item =>
            <ReferenceTile key={item.id} item={item} kind={kind} selected={(kind === 'image' ? imageIds : videoIds).includes(item.id)}
              disabled={uploading || ((kind === 'image' ? imageIds : videoIds).length >= limit && !(kind === 'image' ? imageIds : videoIds).includes(item.id))}
              onSelect={() => select(item, kind)} />) : <p>No {kind === 'image' ? 'images' : 'videos'} in your library yet.</p>}
        </div>
      </div>
      {error && <p role="alert">{error}</p>}
      {kind === 'video' && <p>Select videos in story order. Tara uses the last selected video as the latest episode.</p>}
      {sceneFrame && <p>Select up to eight composed kitchen images in scene order.</p>}
      <footer>
        <input ref={input} type="file" hidden accept={kind === 'image' ? 'image/*,.png,.jpg,.jpeg,.webp,.gif,.bmp,.tif,.tiff' : 'video/*,.mp4,.mov,.webm,.m4v,.avi'} onChange={event => { const file = event.target.files?.[0]; if (file) void upload(file) }} />
        <small>{imageIds.length}/{limit} images{!sceneFrame && ` · ${videoIds.length}/${limit} videos`} selected</small>
        <button type="button" className="cat-video-secondary" disabled={uploading || (kind === 'image' ? imageIds : videoIds).length >= limit} onClick={() => input.current?.click()}>{uploading ? 'Uploading…' : `Upload ${kind}`}</button>
        <button type="button" className="cat-video-primary" disabled={uploading} onClick={() => dialog.current?.close()}>Done</button>
      </footer>
    </dialog>
  </>
}
