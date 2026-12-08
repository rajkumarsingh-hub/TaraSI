import { useEffect, useState } from 'react'

type QualityReview = {
  status?: string
  score?: number
  approval_percent?: number
  transitions_checked?: number
  repair_attempts?: number
  max_iterations?: number
  prompt_match_score?: number
  prompt_match_threshold?: number
  audio_score?: number
  subtitle_score?: number
  audio_review?: { method?: string }
  transitions?: TransitionQuality[]
}
type TransitionQuality = { score?: number; character_score?: number; background_score?: number }

function projectStatus(mount: HTMLElement) {
  let quality: QualityReview | undefined
  try { quality = JSON.parse(mount.dataset.quality || 'null') || undefined } catch { quality = undefined }
  const status = mount.dataset.projectStatus || 'draft'
  const label = status === 'generating' ? 'Generating video' : status === 'generated' ? 'Generated video' : 'Draft'
  const updatedAt = Number(mount.dataset.updatedAt || 0)
  const updated = updatedAt ? new Date(updatedAt * 1000).toLocaleString() : ''
  const lastExportPath = mount.dataset.exportPath || ''
  const weakest = quality?.transitions?.reduce<TransitionQuality | undefined>((current, item) => !current || (item.score ?? Infinity) < (current.score ?? Infinity) ? item : current, undefined)
  const dimensions = weakest && Number.isInteger(weakest.character_score) && Number.isInteger(weakest.background_score)
    ? `, character ${weakest.character_score}, background ${weakest.background_score}` : ''
  const score = Number.isInteger(quality?.score) ? ` · ${quality?.score}/100 (threshold ${quality?.approval_percent ?? 95}%${dimensions})` : ''
  const promptMatch = Number.isInteger(quality?.prompt_match_score)
    ? ` · prompt match ${quality?.prompt_match_score}% (required ${quality?.prompt_match_threshold ?? 98}%; model estimate)` : ''
  const trackScores = `${Number.isInteger(quality?.audio_score) ? ` · audio ${quality?.audio_score}/100` : ''}${Number.isInteger(quality?.subtitle_score) ? ` · subtitles ${quality?.subtitle_score}/100` : ''}`
  const review = quality?.status === 'passed' ? ` · Frame review passed${score} (${quality.transitions_checked} transitions)`
    : quality?.status === 'repaired' ? ` · Frame review passed after ${quality.repair_attempts}/${quality.max_iterations ?? 3} retake iteration(s)${score}`
      : quality?.status === 'attention' ? ` · Frame review needs attention${score}`
        : quality?.status === 'unavailable' ? ' · Frame review unavailable' : ''
  return {
    text: `${label} · saved locally${updated ? ` · ${updated}` : ''}${lastExportPath ? ` · ${lastExportPath}` : ''}${review}${promptMatch}${trackScores}`,
    title: quality?.audio_review?.method ? `Audio review: ${quality.audio_review.method}` : '',
  }
}

export default function VideoProjectLiveStatus({ mount }: { mount: HTMLElement }) {
  const [text, setText] = useState(mount.dataset.label || projectStatus(mount).text)
  const [title, setTitle] = useState(projectStatus(mount).title)
  useEffect(() => { mount.title = title }, [mount, title])
  useEffect(() => {
    const update = (event: Event) => {
      const value = (event as CustomEvent<{ text?: string }>).detail?.text
      setText(typeof value === 'string' ? value : mount.dataset.label || projectStatus(mount).text)
      setTitle(projectStatus(mount).title)
    }
    mount.addEventListener('tara:video-project-status-text', update)
    return () => mount.removeEventListener('tara:video-project-status-text', update)
  }, [mount])
  return <>{text}</>
}
