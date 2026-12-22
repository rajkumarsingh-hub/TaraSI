import { useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useMediaObjectUrl } from './useMediaObjectUrl'
import { requestConfirmation } from './confirmRequest'
import MediaVideoPlayer from './MediaVideoPlayer'
import { useSmartFrame } from './useSmartFrame'

type Asset = { key: string; label: string; style?: string; last_used_at: number; aspect_ratio?: string; asset_type?: string }
const imageUrl = (key: string) => '/api/storyboard/assets/' + encodeURIComponent(key) + '/content'

async function request<T>(body: Record<string, unknown>): Promise<T> {
  const response = await fetch('/api/storyboard', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  const result = await response.json()
  if (!response.ok) throw new Error(result.error || 'Could not load storyboard images.')
  return result as T
}

function Tile({ asset, onOpen, onTrash, onCutout, kind }: { asset: Asset; onOpen: () => void; onTrash: () => void; onCutout: () => void; kind: 'image' | 'video' }) {
  const ref = useRef<HTMLButtonElement>(null)
  const [visible, setVisible] = useState(false)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const onError = useCallback((message: string) => setError(message), [])
  const subject = asset.asset_type === 'character' || asset.asset_type === 'prop'
  const frameAspect = subject || asset.aspect_ratio === '9:16' ? '9:16' : asset.aspect_ratio === '1:1' ? '1:1' : '16:9'
  const position = useSmartFrame('asset', asset.key, frameAspect, visible && kind === 'image')
  const src = useMediaObjectUrl(imageUrl(asset.key) + (subject ? '' : '?thumbnail=1'), visible, onError, retry)
  useEffect(() => {
    const element = ref.current
    const Observer = element?.ownerDocument.defaultView?.IntersectionObserver
    if (!element || !Observer) { setVisible(true); return }
    const observer = new Observer(entries => {
      if (entries.some(e => e.isIntersecting)) { setVisible(true); observer.disconnect() }
    }, { rootMargin: '600px' })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  const aspect = subject ? '9:16' : asset.aspect_ratio
  const ratio = aspect === '9:16' ? '9 / 16' : aspect === '1:1' ? '1 / 1' : '16 / 9'
  const shape = aspect === '9:16' ? 'portrait' : aspect === '1:1' ? 'square' : 'landscape'
  return <div className={'studio-media-card studio-media-' + shape}>
    <button ref={ref} type="button" className={'studio-media-tile image-studio-tile ' + (kind === 'image' ? 'studio-image-tile' : 'studio-video-tile')} style={{ aspectRatio: ratio }}
    onClick={() => {
      if (error) { setError(''); setRetry(n => n + 1) }
      else onOpen()
    }} aria-label={error ? 'Retry storyboard image ' + asset.label : 'Open storyboard image ' + asset.label}
    title={error || asset.label}>
    {error ? <span>Retry</span> : src
      ? <img src={src} alt={asset.label} loading="lazy" style={{ objectFit: kind === 'image' ? 'cover' : 'contain', objectPosition: position }} onError={() => setError('Image could not be displayed.')}/>
      : <span>{asset.label}</span>}
    </button>
    <details className="studio-card-menu"><summary aria-label={'More actions for ' + asset.label}>⋮</summary>
      <div className="studio-media-actions">
        {kind === 'image' && <button type="button" onClick={e => { e.currentTarget.closest('details')!.open = false; onCutout() }}>Create transparent PNG</button>}
        <button type="button" onClick={e => { e.currentTarget.closest('details')!.open = false; onTrash() }}>Move to Bin</button>
      </div>
    </details>
  </div>
}

function Preview({ asset, close, kind }: { asset: Asset; close: () => void; kind: 'image' | 'video' }) {
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const onError = useCallback((message: string) => setError(message), [])
  const src = useMediaObjectUrl(imageUrl(asset.key), true, onError, retry)
  return createPortal(<div className="image-studio-overlay" role="dialog" aria-modal="true" aria-label={asset.label} onClick={close}>
    <div className="image-studio-dialog" onClick={e => e.stopPropagation()}>
      <button type="button" onClick={close}>Close</button>
      {kind === 'video' ? <MediaVideoPlayer source={imageUrl(asset.key)} label={asset.label}/> : error ? <button type="button" onClick={() => { setError(''); setRetry(n => n + 1) }}>Retry image</button>
        : src ? <img src={src} alt={asset.label} style={{ maxWidth: '80vw', maxHeight: '75vh', objectFit: 'contain' }}/>
        : <p role="status">Loading image…</p>}
      <p>{asset.label}</p>
    </div>
  </div>, document.body)
}

function StoryboardGallery({ kind }: { kind: 'image' | 'video' }) {
  const [assets, setAssets] = useState<Asset[]>([])
  const [limit, setLimit] = useState(24)
  const [preview, setPreview] = useState<Asset | null>(null)
  const [error, setError] = useState('')
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    let active = true
    let pending = false
    const load = () => {
      if (pending || !ref.current || !ref.current.parentElement?.getClientRects().length || ref.current.closest('[hidden]')) return
      pending = true
      void request<{ assets: Asset[] }>({ action: 'asset_list', kind }).then(r => {
        if (active) { setAssets(r.assets.sort((a,b) => b.last_used_at - a.last_used_at)); setError('') }
      }).catch(e => { if (active) setError(e instanceof Error ? e.message : 'Could not load storyboard images.') })
        .finally(() => { pending = false })
    }
    const doc = ref.current?.ownerDocument
    load()
    const timer = window.setInterval(load, 10000)
    doc?.addEventListener('tara:open-image-studio', load)
    return () => { active = false; window.clearInterval(timer); doc?.removeEventListener('tara:open-image-studio', load) }
  }, [kind])
  async function trash(asset: Asset) {
    const doc = ref.current?.ownerDocument
    if (!doc || !await requestConfirmation(doc, 'Move “' + asset.label + '” to Temporary Bin?')) return
    try {
      await request({ action: 'asset_trash', key: asset.key })
      setAssets(current => current.filter(item => item.key !== asset.key))
      if (preview?.key === asset.key) setPreview(null)
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }
  async function cutout(asset: Asset) {
    try {
      setError('')
      await request({ action: 'asset_cutout', key: asset.key })
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }
  return <div ref={ref} style={{ display: 'contents' }}>{assets.length > 0 && <section className={'studio-gallery-group' + (kind === 'image' ? ' storyboard-assets-section' : '')}>
    <h3>{kind === 'image' ? 'Storyboard assets' : 'Storyboard scenes'}</h3>
    <div className="studio-gallery-grid">{assets.slice(0,limit).map(asset => <Tile key={asset.key} asset={asset} kind={kind} onOpen={() => setPreview(asset)} onTrash={() => void trash(asset)} onCutout={() => void cutout(asset)}/>)}</div>
    {error && <p role="alert">{error}</p>}
    {assets.length > limit && <button type="button" onClick={() => setLimit(n => n + 24)}>Show more</button>}
    {preview && <Preview key={preview.key} asset={preview} kind={kind} close={() => setPreview(null)}/>}
  </section>}</div>
}

export default function StoryboardImageGallery() { return <StoryboardGallery kind="image"/> }
export function StoryboardVideoGallery() { return <StoryboardGallery kind="video"/> }
