import { useEffect, useRef, useState } from 'react'

type Media = { id: string; filename: string; aspect_ratio?: string; thumbnail_url?: string }

export default function VideoEpisodeSource({ value, onChange, disabled, onBusy }: {
  value: string; onChange: (id: string, aspect?: string) => void; disabled: boolean; onBusy: (busy: boolean) => void
}) {
  const [videos, setVideos] = useState<Media[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const input = useRef<HTMLInputElement>(null)

  const reload = async () => {
    const response = await fetch('/api/media?kind=video', { cache: 'no-store' })
    const result = await response.json()
    if (!response.ok) throw new Error(result.error || 'Could not load library videos.')
    setVideos([...(result.uploaded || []), ...(result.generated || [])])
  }
  useEffect(() => { void reload().catch(reason => setError(String(reason.message || reason))) }, [])

  const upload = async (file: File) => {
    setBusy(true); onBusy(true); setError('')
    try {
      const body = new FormData(); body.append('file', file)
      const response = await fetch('/api/media/upload', { method: 'POST', body })
      const result = await response.json()
      if (!response.ok || !result.media) throw new Error(result.error || 'Could not upload this video.')
      setVideos(current => [result.media, ...current.filter(item => item.id !== result.media.id)])
      onChange(result.media.id, result.media.aspect_ratio)
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not upload this video.') }
    finally { setBusy(false); onBusy(false); if (input.current) input.current.value = '' }
  }
  const selected = videos.find(item => item.id === value)
  return <section className="cat-video-card">
    <div className="cat-video-section-head"><div><h2>Reference video (Optional)</h2><p>Use an earlier episode for the cast, setting and visual style. Tara analyzes it locally when planning.</p></div></div>
    <label className="cat-video-field">Earlier episode
      <select value={value} disabled={disabled || busy} onChange={event => {
        const item = videos.find(video => video.id === event.target.value)
        onChange(event.target.value, item?.aspect_ratio)
      }}>
        <option value="">No reference video</option>
        {value && !selected && <option value={value}>Saved reference video</option>}
        {videos.map(item => <option key={item.id} value={item.id}>{item.filename}</option>)}
      </select>
    </label>
    {selected?.thumbnail_url && <img src={selected.thumbnail_url} alt="Reference video preview" style={{ width: 160, maxWidth: '100%', borderRadius: 8 }} />}
    <input ref={input} type="file" accept="video/*,.mov,.mp4,.webm,.avi,.m4v" hidden onChange={event => { const file = event.target.files?.[0]; if (file) void upload(file) }} />
    <button type="button" className="cat-video-secondary" disabled={disabled || busy} onClick={() => input.current?.click()}>{busy ? 'Uploading…' : 'Upload reference video'}</button>
    {error && <p role="alert">{error}</p>}
  </section>
}
