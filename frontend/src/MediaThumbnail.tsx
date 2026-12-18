import { useCallback, useState } from 'react'
import { useMediaObjectUrl } from './useMediaObjectUrl'

/** Media URLs need to pass through the desktop fetch bridge before use in an image. */
export default function MediaThumbnail({ id, kind, alt, className }: {
  id: string; kind: 'image' | 'video'; alt: string; className?: string
}) {
  const [fallbackId, setFallbackId] = useState('')
  const original = kind === 'image' || fallbackId === id
  const source = `/api/media/${encodeURIComponent(id)}/content${original ? '' : '?thumbnail=1'}`
  const fallback = useCallback(() => setFallbackId(id), [id])
  const url = useMediaObjectUrl(source, true, kind === 'video' && !original ? fallback : undefined)
  if (!url) return <span className={className} role="img" aria-label={alt} />
  if (kind === 'video' && original) return <video className={className} src={url} preload="auto" muted playsInline aria-label={alt} />
  return <img className={className} src={url} alt={alt} onError={() => { if (kind === 'video') setFallbackId(id) }} />
}
