import { useEffect, useState, type SyntheticEvent } from 'react'
import { useMediaObjectUrl } from './useMediaObjectUrl'

export default function MediaVideoPlayer({ source, label, className }: {
  source: string; label: string; className?: string
}) {
  const [error, setError] = useState('')
  const [poster, setPoster] = useState('')
  const url = useMediaObjectUrl(source || undefined, true, setError)
  useEffect(() => { setError(''); setPoster('') }, [source])
  const captureFirstFrame = (event: SyntheticEvent<HTMLVideoElement>) => {
    const video = event.currentTarget
    if (!video.videoWidth || !video.videoHeight || video.currentTime > 0.1) return
    try {
      const canvas = document.createElement('canvas')
      canvas.width = video.videoWidth
      canvas.height = video.videoHeight
      const context = canvas.getContext('2d')
      if (!context) return
      context.drawImage(video, 0, 0, canvas.width, canvas.height)
      setPoster(canvas.toDataURL('image/jpeg', 0.88))
    } catch { /* The native player can still display the decoded frame. */ }
  }
  if (error) return <div role="alert">This video could not be played. {error}</div>
  if (!url) return <div role="status">Loading video…</div>
  return <video key={url} className={className} src={url} poster={poster || undefined} controls playsInline preload="auto"
    onLoadedData={captureFirstFrame}
    aria-label={label} onError={() => setError('The video format could not be decoded.')} />
}
