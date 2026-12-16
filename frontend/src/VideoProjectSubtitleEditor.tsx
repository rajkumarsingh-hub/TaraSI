import { useState } from 'react'

type SubtitleResult = {
  subtitleTrack?: string
  score?: number | null
  subtitlePath?: string
  error?: string
}

function asSrt(value: string): string {
  const body = value.replace(/\r\n?/g, '\n').replace(/^WEBVTT[^\n]*\n+/, '').trim()
  if (!body) return ''
  return body.split(/\n\s*\n/).map((block, index) => {
    const lines = block.split('\n')
    const timing = lines.findIndex(line => line.includes('-->'))
    if (timing < 0) return block
    return [String(index + 1), lines[timing].replace(/(\d{2}:\d{2}:\d{2})\.(\d{3})/g, '$1,$2'), ...lines.slice(timing + 1)].join('\n')
  }).join('\n\n') + '\n'
}

export default function VideoProjectSubtitleEditor({ mount }: { mount: HTMLElement }) {
  const [track, setTrack] = useState(asSrt(mount.dataset.subtitleTrack || ''))
  const [score, setScore] = useState(mount.dataset.subtitleScore || '')
  const [status, setStatus] = useState(mount.dataset.subtitlePath
    ? `Selectable subtitle track embedded in MP4: ${mount.dataset.subtitlePath}`
    : 'Edit SRT cues here. Saving embeds a switchable track in the MP4.')
  const [saving, setSaving] = useState(false)
  const version = mount.dataset.version || '1'

  const save = async () => {
    if (saving) return
    setSaving(true)
    setStatus('Saving subtitle track…')
    try {
      const response = await fetch('/api/video/subtitles', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project_id: mount.dataset.projectId, export_index: Number(mount.dataset.exportIndex || 0), content: track }),
      })
      const data = await response.json()
      if (!response.ok) throw new Error(data.error || 'Subtitle track was not saved.')
      const result: SubtitleResult = { subtitleTrack: data.export?.subtitle_track, score: data.export?.quality_review?.subtitle_score, subtitlePath: data.export?.subtitle_path }
      setTrack(result.subtitleTrack || track)
      setScore(Number.isInteger(result.score) ? String(result.score) : '')
      setStatus(`Saved selectable track inside MP4: ${result.subtitlePath || ''}`)
      mount.dataset.subtitleTrack = result.subtitleTrack || track
      mount.dataset.subtitleScore = Number.isInteger(result.score) ? String(result.score) : ''
      mount.dataset.subtitlePath = result.subtitlePath || ''
    } catch (error) {
      setStatus(`Subtitle track was not saved. ${error instanceof Error ? error.message : String(error)}`)
    } finally { setSaving(false) }
  }

  return <details className="video-subtitle-editor">
    <summary>Version {version} · Subtitle track{score ? ` · ${score}/100` : ''}</summary>
    <textarea
      rows={8}
      maxLength={20000}
      spellCheck
      aria-label={`Version ${version} SRT subtitle track`}
      value={track}
      onChange={(event) => setTrack(event.target.value)}
    />
    <button type="button" className="video-secondary" disabled={saving} onClick={save}>
      {saving ? 'Saving…' : 'Save subtitle track'}
    </button>
    <small>{status}</small>
  </details>
}
