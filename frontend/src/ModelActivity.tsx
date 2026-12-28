import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { requestConfirmation } from './confirmRequest'

type Activity = {
  id: string; name: string; kind: string; status: string; detail?: string
  bytes?: number; total_bytes?: number; progress_percent?: number; resumable?: boolean; audio_download?: boolean; estimated?: boolean
}

export default function ModelActivity({ panel }: { panel: HTMLElement }) {
  const [models, setModels] = useState<Activity[]>([])
  const [error, setError] = useState('')
  const [pendingId, setPendingId] = useState('')
  const resume = async (id: string) => {
    setPendingId(id)
    try {
      const response = await fetch(`/api/models/install/${encodeURIComponent(id)}/resume`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not resume this download.')
      setError('')
      panel.ownerDocument.dispatchEvent(new CustomEvent('tara:settings-refresh-request'))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not resume this download.')
    } finally { setPendingId('') }
  }
  const downloadAudio = async () => {
    setPendingId('qwen2-audio')
    try {
      const response = await fetch('/api/models/audio/download', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not start the audio download.')
      setError('')
      setModels(current => current.map(model => model.id === 'qwen2-audio' ? {
        ...model, status: 'downloading', estimated: false, progress_percent: 0, bytes: 0, detail: 'Starting download…',
      } : model))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not start the audio download.')
    } finally { setPendingId('') }
  }
  useEffect(() => {
    let stopped = false
    let pending = false
    const refresh = async () => {
      if (stopped || pending || panel.classList.contains('hidden')) return
      pending = true
      try {
        const response = await fetch('/api/models/activity', { cache: 'no-store' })
        const result = await response.json()
        if (!response.ok) throw new Error(result.error || 'Could not load model activity.')
        const progress = panel.ownerDocument.getElementById('modelSetupProgress')
        const active = result.active_setup
        if (progress && active?.job_id) {
          let current = ''
          try { current = JSON.parse(progress.dataset.setupProgressState || '{}').active?.job_id || '' } catch { /* no current job */ }
          if (current !== active.job_id) {
            progress.dataset.setupProgressState = JSON.stringify({ active })
            progress.dispatchEvent(new CustomEvent('tara:model-setup-progress-state', { detail: { active } }))
          }
        }
        if (!stopped) { setModels(Array.isArray(result.models) ? result.models : []); setError('') }
      } catch (reason) {
        if (!stopped) setError(reason instanceof Error ? reason.message : 'Could not load model activity.')
      } finally { pending = false }
    }
    void refresh()
    const timer = window.setInterval(() => void refresh(), 2500)
    const observer = new MutationObserver(() => void refresh())
    observer.observe(panel, { attributes: true, attributeFilter: ['class'] })
    return () => { stopped = true; window.clearInterval(timer); observer.disconnect() }
  }, [panel])
  const audio = models.filter(model => ['mlx-audio', 'qwen2-audio', 'stable_audio_3_small_sfx'].includes(model.id))
  const otherModels = models.filter(model => !['mlx-audio', 'qwen2-audio', 'stable_audio_3_small_sfx'].includes(model.id) && model.status !== 'downloading')
  const downloadStable = async () => {
    const accepted = await requestConfirmation(panel.ownerDocument, 'Stable Audio 3 Small SFX requires accepting the Stability AI and Gemma terms on Hugging Face and signing in locally. It needs about 12 GB free disk. Download and install?')
    if (!accepted) return
    setPendingId('stable_audio_3_small_sfx')
    try {
      const response = await fetch('/api/models/install', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ model_id: 'stable_audio_3_small_sfx', accepted_terms: true }) })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not start the installation.')
      setError('')
      setModels(current => current.map(model => model.id === 'stable_audio_3_small_sfx' ? { ...model, status: 'downloading', detail: 'Preparing installation…' } : model))
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not start the installation.') }
    finally { setPendingId('') }
  }
  const audioCards = panel.querySelector('#audioModelCards')
  const installedAudioSummary = panel.querySelector('#installedAudioModelSummary')
  const audioCapability = panel.querySelector('#audioCapabilityStatus')
  const audioModel = audio.find(model => model.id === 'qwen2-audio')
  const installedAudio = audio.filter(model => model.status === 'installed')
  const availableAudio = audio.filter(model => model.status !== 'installed')
  const installedSummary = panel.querySelector('#installedModelSummary') as HTMLElement | null
  if (installedSummary && installedAudio.length) installedSummary.hidden = false
  return <>
  {installedAudioSummary && createPortal(installedAudio.map(model => <div className="installed-model-summary-row" key={model.id}>
    <strong>{model.name}</strong>
    <span>{model.id === 'stable_audio_3_small_sfx' ? 'Installed · ambient sound effects generation · up to 120 seconds per clip · Stability AI and Gemma terms' : model.id === 'mlx-audio' ? 'Installed · Apple Silicon audio model runtime' : 'Installed · audio understanding and listening model · ~6.56 GB download'}</span>
    {model.id === 'stable_audio_3_small_sfx' && <a href="https://huggingface.co/stabilityai/stable-audio-3-small-sfx" rel="noreferrer">Model card and license</a>}
  </div>), installedAudioSummary)}
  {audioCards && createPortal(availableAudio.map(model => {
    const percent = Math.max(0, Math.min(100, Number(model.progress_percent || 0)))
    const label = model.status === 'missing' ? 'Not installed' : model.status === 'incomplete' ? 'Incomplete' : model.status === 'downloading' ? 'Downloading' : model.status === 'installed' ? 'Installed' : 'Unverified'
    return <article className="model-setup-card" key={model.id}>
      <header><h4>{model.name}</h4><span className="compatibility-pill">{label}</span></header>
      <p>{model.id === 'stable_audio_3_small_sfx' ? 'Generates stereo ambient sound effects up to 120 seconds per clip.' : model.id === 'mlx-audio' ? 'Runtime library for audio models on Apple Silicon.' : 'Audio understanding and listening model. Used by the local listening helper; it does not generate video or chat responses.'}</p>
      <div className="model-setup-specs">
        <div><small>Type</small><strong>{model.id === 'stable_audio_3_small_sfx' ? 'Ambient audio generation' : model.id === 'mlx-audio' ? 'Runtime' : 'Audio understanding'}</strong></div>
        {model.id === 'qwen2-audio' && <div><small>Download</small><strong>~6.56 GB</strong></div>}
      </div>
      {model.status === 'downloading' && <><progress max={100} value={percent} aria-label="Qwen2-Audio download progress" /><p>{percent.toFixed(1)}%</p></>}
      {model.status !== 'missing' && <p>{model.detail}</p>}
      {model.id === 'stable_audio_3_small_sfx' && <>
        <p><a href="https://huggingface.co/stabilityai/stable-audio-3-small-sfx" rel="noreferrer">Model card and license</a> · <a href="https://huggingface.co/google/t5gemma-b-b-ul2" rel="noreferrer">Gemma terms</a></p>
        {model.status !== 'installed' && model.status !== 'downloading' && <button type="button" className="model-install-button" disabled={Boolean(pendingId)} onClick={() => void downloadStable()}>Download and install</button>}
      </>}
      {model.audio_download && model.status !== 'installed' && model.status !== 'downloading' &&
        <button type="button" className="model-install-button" disabled={Boolean(pendingId)} onClick={() => void downloadAudio()}>
          {pendingId === model.id ? 'Starting…' : model.status === 'missing' ? 'Download 6.56 GB' : model.estimated ? 'Download again' : 'Resume download'}
        </button>}
    </article>
  }), audioCards)}
  {audioCapability && createPortal(<div className="model-capability-row">
    <div><strong>Audio understanding</strong><small>Local listening and speech analysis.</small></div>
    <div className="model-capability-hint">Qwen2-Audio: {audioModel?.status === 'installed' ? 'installed' : audioModel?.status === 'downloading' ? 'downloading' : 'not ready'}. The listening helper is separate from automatic video review. <a href="#audioModelCards">Audio tools</a></div>
  </div>, audioCapability)}
  {(otherModels.length > 0 || error) && <section className="model-activity" aria-label="Local model activity">
    <h3>Installed models and downloads</h3>
    {error && <p role="status">{error}</p>}
    {otherModels.map(model => {
      const percent = Math.max(0, Math.min(100, Number(model.progress_percent || 0)))
      const size = model.total_bytes ? ` · ${((model.bytes || 0) / 1e9).toFixed(2)} / ${(model.total_bytes / 1e9).toFixed(2)} GB` : ''
      const status = model.status === 'installed' ? 'Installed' : model.status === 'downloading' ? 'Downloading' : model.status === 'incomplete' ? 'Incomplete' : 'Unverified'
      return <article className="model-activity-row" key={model.id}>
        <div><strong>{model.name}</strong><span>{status}{size}</span></div>
        {model.status !== 'installed' && (model.total_bytes || model.status === 'downloading') && <progress max={100} value={percent} aria-label={`${model.name} download progress`} />}
        <small>{model.detail}{model.estimated ? ' (estimated)' : ''}{model.status !== 'installed' && (model.total_bytes || model.status === 'downloading') ? ` · ${percent.toFixed(1)}%` : ''}</small>
        {model.audio_download && model.status !== 'installed' && model.status !== 'downloading' && <button type="button" className="memory-close" disabled={Boolean(pendingId)} onClick={() => void downloadAudio()}>{pendingId === model.id ? 'Starting…' : model.estimated ? 'Download again (6.56 GB)' : 'Resume download'}</button>}
        {model.status === 'incomplete' && model.resumable && <button type="button" className="memory-close" disabled={Boolean(pendingId)} onClick={() => void resume(model.id)}>{pendingId === model.id ? 'Resuming…' : 'Resume download'}</button>}
      </article>
    })}
  </section>}
  </>
}
