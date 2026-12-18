import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'
import VideoGenerationPipeline, { type VideoFrameProgress, type VideoPipelineStep } from './VideoGenerationPipeline'
import MediaVideoPlayer from './MediaVideoPlayer'
import MediaThumbnail from './MediaThumbnail'

type Character = {
  id: string; name: string; description: string; dialogue_style?: string; voice_name?: string
  voice_description?: string; video_guidance?: string; image_guidance?: string
  video_specs?: Record<string, string>; reference_images?: string[]; reference_video?: string
  generated_media_id?: string
}
type Voice = { name: string; engine_voice?: string; installed?: boolean; locale?: string }

const mediaUrl = (id: string) => `/api/media/${encodeURIComponent(id)}/content`
function errorMessage(error: unknown): string {
  if (error instanceof Error && error.message) return error.message
  if (typeof error === 'string' && error) return error
  if (error && typeof error === 'object') {
    const detail = error as { message?: unknown; error?: unknown; progress?: unknown }
    for (const value of [detail.message, detail.error, detail.progress]) if (typeof value === 'string' && value) return value
    try { return JSON.stringify(error) } catch { /* use the generic text below */ }
  }
  return String(error || 'Character video generation failed.')
}

function setCharacterScreen(document: Document, screen: 'gallery' | 'details' | 'form') {
  const panels: Record<string, string> = { gallery: 'studioCharactersContent', details: 'videoCharacterDetailsContent', form: 'videoCharacterFormContent' }
  for (const [name, id] of Object.entries(panels)) { const panel = document.getElementById(id); if (panel) panel.hidden = name !== screen }
}

function useCharacter(mount: HTMLElement) {
  const [character, setCharacter] = useState<Character | null>(null)
  const [feedback, setFeedback] = useState('')
  useEffect(() => {
    const update = (event: Event) => setCharacter((event as CustomEvent<{ character?: Character }>).detail?.character || null)
    const showFeedback = (event: Event) => setFeedback((event as CustomEvent<{ text?: string }>).detail?.text || '')
    mount.addEventListener('tara:video-character-display', update)
    mount.addEventListener('tara:video-character-feedback', showFeedback)
    return () => {
      mount.removeEventListener('tara:video-character-display', update)
      mount.removeEventListener('tara:video-character-feedback', showFeedback)
    }
  }, [mount])
  return { character, feedback, setCharacter, setFeedback }
}

export function VideoCharacterDetails({ mount }: { mount: HTMLElement }) {
  const { character, feedback, setCharacter, setFeedback } = useCharacter(mount)
  const [busy, setBusy] = useState(false)
  const [pipeline, setPipeline] = useState<{ progress: string; percent: number; steps: VideoPipelineStep[]; elapsed?: number; remaining?: number | null; frames?: VideoFrameProgress; operation?: string; complete?: boolean; running?: boolean } | null>(null)
  const pipelineTimer = useRef<number | null>(null)
  useEffect(() => () => { if (pipelineTimer.current !== null) window.clearTimeout(pipelineTimer.current) }, [])
  if (!character) return null
  const edit = () => {
    mount.ownerDocument.getElementById('videoCharacterEditorMount')?.dispatchEvent(new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)('tara:video-character-editor-setup', { detail: { character } }))
    setCharacterScreen(mount.ownerDocument, 'form')
  }
  const generate = async () => {
    if (busy) return
    setBusy(true)
    setFeedback('Preparing the character video…')
    setPipeline({ progress: 'Preparing character video…', percent: 2, steps: [] })
    if (pipelineTimer.current !== null) window.clearTimeout(pipelineTimer.current)
    try {
      const startedResponse = await fetch('/api/video/characters/generate', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: character.id }),
      })
      const started = await startedResponse.json()
      if (!startedResponse.ok) throw new Error(started.error || 'Character video generation could not start.')
      let status = ''
      while (status !== 'complete' && status !== 'failed' && status !== 'cancelled') {
        await new Promise(resolve => window.setTimeout(resolve, 750))
        const response = await fetch(`/api/video/jobs/${encodeURIComponent(started.job_id)}`, { cache: 'no-store' })
        const job = await response.json()
        if (!response.ok) throw new Error(job.error || 'Character video status is unavailable.')
        status = job.status || ''
        setFeedback(job.progress || 'Generating the character video…')
        setPipeline({ progress: job.progress || 'Generating the character video…', percent: Number(job.progress_percent || 0), steps: Array.isArray(job.pipeline_steps) ? job.pipeline_steps : [], elapsed: typeof job.elapsed_seconds === 'number' ? job.elapsed_seconds : undefined, remaining: typeof job.estimated_remaining_seconds === 'number' ? job.estimated_remaining_seconds : null, operation: job.current_operation, frames: job.frame_progress && typeof job.frame_progress === 'object' ? job.frame_progress as VideoFrameProgress : undefined, running: !['complete', 'failed', 'cancelled'].includes(status) })
        if (status === 'failed' || status === 'cancelled') throw new Error(job.progress || 'Character video generation did not finish.')
      }
      setPipeline(current => current ? { ...current, percent: 100, remaining: 0, complete: true, running: false, steps: current.steps.map(step => ({ ...step, status: 'complete' })) } : current)
      const response = await fetch('/api/video/characters', { cache: 'no-store' })
      const result = await response.json()
      const updated = (result.characters || []).find((item: Character) => item.id === character.id) as Character | undefined
      if (updated) setCharacter(updated)
      mount.dispatchEvent(new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)('tara:video-character-display', { detail: { character: updated || character } }))
      dispatchBridgeEvent(mount.ownerDocument, 'tara:video-character-list-refresh-request')
      setFeedback('Character video generated.')
      pipelineTimer.current = window.setTimeout(() => setPipeline(null), 5000)
    } catch (error) {
      setFeedback(errorMessage(error))
      setPipeline(current => current ? { ...current, progress: errorMessage(error), running: false, steps: current.steps.map(step => step.status === 'active' ? { ...step, status: 'failed' } : step) } : current)
      pipelineTimer.current = window.setTimeout(() => setPipeline(null), 5000)
    } finally { setBusy(false) }
  }
  const specs = character.video_specs || {}
  const fields: [string, string | undefined][] = [
    ['Character name', character.name], ['Visual identity', character.description], ['Dialogue style', character.dialogue_style],
    ['Character voice', character.voice_name], ['Voice direction', character.voice_description],
    ['Video-generation guidance', character.video_guidance || character.image_guidance],
    ['Aspect ratio', specs.aspect_ratio || '9:16'], ['Frame rate', `${specs.frame_rate || '24'} fps`],
    ['Resolution', specs.resolution || '576p'], ['Video style', specs.style],
  ]
  const optional = new Set(['Dialogue style', 'Character voice', 'Voice direction', 'Video-generation guidance', 'Video style'])
  const images = character.reference_images || []
  return <>
    <button type="button" className="studio-character-back" onClick={() => setCharacterScreen(mount.ownerDocument, 'gallery')}>← Characters</button>
    <h2 className="video-section-title">{character.name}</h2>
    {(images.length > 0 || character.reference_video || character.generated_media_id) && <div className="studio-character-media-preview">
      {images.map((id, index) => <MediaThumbnail key={id} id={id} kind="image" alt={`${character.name} reference ${index + 1}`} />)}
      {character.reference_video && <MediaVideoPlayer source={mediaUrl(character.reference_video)} label={`${character.name} reference video`} />}
      {character.generated_media_id && <MediaVideoPlayer source={mediaUrl(character.generated_media_id)} label={`${character.name} generated video`} />}
    </div>}
    <dl className="studio-character-details">{fields.filter(([label, value]) => value || !optional.has(label)).flatMap(([label, value]) => [
      <dt key={`term-${label}`}>{label}</dt>, <dd key={`value-${label}`}>{value || ''}</dd>,
    ])}</dl>
    <div className="studio-character-actions studio-character-details-actions">
      <button type="button" className="video-submit" disabled={busy} onClick={() => void generate()}>{busy ? 'Generating Character…' : 'Generate Character'}</button>
      <button type="button" className="video-secondary" disabled={busy} onClick={edit}>Edit Configuration</button>
    </div>
    {pipeline && <VideoGenerationPipeline characterVideo progress={pipeline.progress} progressPercent={pipeline.percent} steps={pipeline.steps} frameProgress={pipeline.frames} currentOperation={pipeline.operation} elapsedSeconds={pipeline.elapsed} estimatedRemainingSeconds={pipeline.remaining} complete={pipeline.complete} running={pipeline.running} />}
    <div className="video-feedback" role="status" aria-live="polite">{feedback}</div>
  </>
}

type CharacterFields = {
  name: string; description: string; dialogue_style: string; voice_name: string; voice_description: string
  video_guidance: string; aspect_ratio: string; frame_rate: string; resolution: string; style: string
}
type UploadItem = { id: string; filename: string; kind: 'image' | 'video' }
const emptyFields: CharacterFields = { name: '', description: '', dialogue_style: '', voice_name: '', voice_description: '', video_guidance: '', aspect_ratio: '9:16', frame_rate: '24', resolution: '576p', style: '' }

function fieldsFor(character?: Character): CharacterFields {
  const specs = character?.video_specs || {}
  return {
    name: character?.name || '', description: character?.description || '', dialogue_style: character?.dialogue_style || '',
    voice_name: character?.voice_name || '', voice_description: character?.voice_description || '', video_guidance: character?.video_guidance || character?.image_guidance || '',
    aspect_ratio: specs.aspect_ratio || '9:16', frame_rate: specs.frame_rate || '24', resolution: specs.resolution || '576p', style: specs.style || '',
  }
}

const voiceDirections = ['Warm and friendly', 'Bright and energetic', 'Calm and reassuring', 'Low and steady', 'Playful and expressive', 'Soft and thoughtful', 'Confident and clear', 'Gentle and measured']

export function VideoCharacterEditor({ mount }: { mount: HTMLElement }) {
  const [character, setCharacter] = useState<Character | null>(null)
  const [fields, setFields] = useState(emptyFields)
  const [images, setImages] = useState<string[]>([])
  const [video, setVideo] = useState('')
  const [voices, setVoices] = useState<Voice[]>([])
  const [feedback, setFeedback] = useState('')
  const [saving, setSaving] = useState(false)
  const [uploading, setUploading] = useState(false)
  const nameInput = useRef<HTMLInputElement>(null)
  const imageInputs = useRef<Array<HTMLInputElement | null>>([])
  const videoInput = useRef<HTMLInputElement>(null)
  const sessionUploads = useRef<string[]>([])

  useEffect(() => {
    const setup = (event: Event) => {
      const value = (event as CustomEvent<{ character?: Character }>).detail?.character || null
      setCharacter(value)
      setFields(fieldsFor(value || undefined))
      setImages((value?.reference_images || []).slice(0, 5))
      setVideo(value?.reference_video || '')
      setFeedback('')
      setSaving(false)
      sessionUploads.current = []
      requestAnimationFrame(() => nameInput.current?.focus())
    }
    mount.addEventListener('tara:video-character-editor-setup', setup)
    void fetch('/api/settings', { cache: 'no-store' }).then(response => response.json()).then(result => {
      const next = (result.voices || []).filter((voice: Voice) => voice.installed !== false)
      setVoices(next)
    }).catch(() => setVoices([]))
    return () => mount.removeEventListener('tara:video-character-editor-setup', setup)
  }, [mount])

  const update = (key: keyof CharacterFields, value: string) => setFields(previous => ({ ...previous, [key]: value }))
  const upload = async (file: File, kind: 'image' | 'video', slot?: number) => {
    setUploading(true)
    setFeedback('Uploading…')
    try {
      const body = new FormData()
      body.append('file', file)
      const response = await fetch('/api/media/upload', { method: 'POST', body })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'The file could not be uploaded.')
      const item = result.media as UploadItem
      sessionUploads.current = [...sessionUploads.current, item.id]
      if (kind === 'image') {
        const targetSlot = slot ?? Math.max(images.findIndex(value => !value), images.length)
        const replaced = images[targetSlot]
        if (replaced) void discardNewUpload(replaced)
        setImages(current => { const next = [...current]; next[targetSlot] = item.id; return next.slice(0, 5) })
      }
      else {
        if (video) void discardNewUpload(video)
        setVideo(item.id)
      }
      setFeedback('')
    } catch (error) { setFeedback(error instanceof Error ? error.message : 'The file could not be uploaded.') }
    finally { setUploading(false) }
  }
  const discardNewUpload = async (id: string) => {
    if (!sessionUploads.current.includes(id)) return
    await fetch(`/api/media/${encodeURIComponent(id)}/trash`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).catch(() => undefined)
    sessionUploads.current = sessionUploads.current.filter(value => value !== id)
  }
  const removeImage = (id: string) => {
    setImages(current => current.map(value => value === id ? '' : value))
    void discardNewUpload(id)
  }
  const clearVideo = () => {
    const id = video
    setVideo('')
    if (id) void discardNewUpload(id)
  }
  const cancel = () => {
    sessionUploads.current.forEach(id => void fetch(`/api/media/${encodeURIComponent(id)}/trash`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).catch(() => undefined))
    sessionUploads.current = []
    if (character) {
      mount.ownerDocument.getElementById('videoCharacterDetailsMount')?.dispatchEvent(new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)('tara:video-character-display', { detail: { character } }))
      setCharacterScreen(mount.ownerDocument, 'details')
    } else setCharacterScreen(mount.ownerDocument, 'gallery')
  }

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (saving || uploading) return
    setSaving(true)
    setFeedback('Saving character configuration…')
    try {
      const response = await fetch('/api/video/characters', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          id: character?.id || '', name: fields.name, description: fields.description,
          dialogue_style: fields.dialogue_style, voice_name: fields.voice_name,
          voice_description: fields.voice_description, video_guidance: fields.video_guidance,
          video_specs: { aspect_ratio: fields.aspect_ratio, frame_rate: fields.frame_rate, resolution: fields.resolution, style: fields.style },
          reference_images: images.filter(Boolean), reference_video: video,
        }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Character was not saved.')
      const saved = result.character as Character
      setCharacter(saved)
      setFields(fieldsFor(saved))
      sessionUploads.current = []
      setCharacterScreen(mount.ownerDocument, 'details')
      mount.ownerDocument.getElementById('videoCharacterDetailsMount')?.dispatchEvent(new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)('tara:video-character-display', { detail: { character: saved } }))
      dispatchBridgeEvent(mount.ownerDocument, 'tara:video-character-list-refresh-request')
      setFeedback('Character configuration saved.')
    } catch (error) { setFeedback(`Character was not saved. ${error instanceof Error ? error.message : String(error)}`) }
    finally { setSaving(false) }
  }

  const handleImage = (index: number) => (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.currentTarget.files?.[0]
    event.currentTarget.value = ''
    if (file) void upload(file, 'image', index)
  }
  const videoChange = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.currentTarget.files?.[0]
    event.currentTarget.value = ''
    if (file) void upload(file, 'video')
  }

  return <>
    <button type="button" className="studio-character-back" onClick={cancel} disabled={saving || uploading}>← Cancel</button>
    <h2 className="video-section-title">{character ? `Edit ${character.name}` : 'Add Character'}</h2>
    <form className="video-form studio-character-form" id="videoCharacterForm" onSubmit={submit}>
      <label>Character name<input ref={nameInput} maxLength={80} placeholder="Tara can choose a name from the guidance" value={fields.name} onChange={event => update('name', event.target.value)} /></label>
      <label>Dialogue style<input maxLength={250} placeholder="Warm, curious, short sentences" value={fields.dialogue_style} onChange={event => update('dialogue_style', event.target.value)} /></label>
      <label className="wide">Visual identity<textarea maxLength={8000} required placeholder="Face, hair, clothing, build, colors, and distinctive features" value={fields.description} onChange={event => update('description', event.target.value)} /></label>
      <label>Character voice<select value={fields.voice_name} onChange={event => update('voice_name', event.target.value)}>
        <option value="">Choose a voice</option>{voices.map(voice => <option key={voice.engine_voice || voice.name} value={voice.engine_voice || voice.name}>{voice.name}{voice.locale ? ` · ${voice.locale}` : ''}</option>)}
      </select></label>
      <label>Voice direction<select value={fields.voice_description} onChange={event => update('voice_description', event.target.value)}>
        <option value="">Choose a direction</option>{fields.voice_description && !voiceDirections.includes(fields.voice_description) && <option value={fields.voice_description}>{fields.voice_description}</option>}{voiceDirections.map(direction => <option key={direction}>{direction}</option>)}
      </select></label>
      <label className="wide">Video-generation guidance<textarea maxLength={4000} placeholder="Describe how the character should look, move, and appear on video" value={fields.video_guidance} onChange={event => update('video_guidance', event.target.value)} /></label>
      <section className="wide studio-character-upload-section" aria-label="Character reference images">
        <strong>Character images</strong><div className="studio-character-upload-grid">
          {Array.from({ length: 5 }, (_, index) => {
            const id = images[index]
            return <div className="studio-character-upload-wrap" key={`image-${index}`}>
              <button type="button" className={`studio-character-upload-frame ${id ? 'has-media' : ''}`} onClick={() => imageInputs.current[index]?.click()} aria-label={id ? `Replace character image ${index + 1}` : `Add character image ${index + 1}`} disabled={uploading}>
                {id ? <MediaThumbnail id={id} kind="image" alt={`Character reference ${index + 1}`} /> : <><span>+</span><small>Image {index + 1}</small></>}
              </button>
              {id && <button type="button" className="studio-character-remove-media" aria-label={`Remove character image ${index + 1}`} onClick={() => removeImage(id)}>×</button>}
              <input ref={element => { imageInputs.current[index] = element }} type="file" accept="image/*" hidden onChange={handleImage(index)} />
            </div>
          })}
        </div>
      </section>
      <section className="wide studio-character-upload-section" aria-label="Character reference video">
        <strong>Character video</strong><div className="studio-character-upload-grid studio-character-video-grid">
          <div className="studio-character-upload-wrap">
            <button type="button" className={`studio-character-upload-frame studio-character-video-frame ${video ? 'has-media' : ''}`} onClick={() => videoInput.current?.click()} aria-label={video ? 'Replace character video' : 'Add character video'} disabled={uploading}>
              {video ? <MediaThumbnail id={video} kind="video" alt="Character video thumbnail" /> : <><span>+</span><small>Video</small></>}
            </button>
            {video && <button type="button" className="studio-character-remove-media" aria-label="Remove character video" onClick={clearVideo}>×</button>}
            <input ref={videoInput} type="file" accept="video/*" hidden onChange={videoChange} />
          </div>
        </div>
      </section>
      <div className="character-spec-group"><strong>Video specifications</strong>
        <label>Aspect ratio<select value={fields.aspect_ratio} onChange={event => update('aspect_ratio', event.target.value)}><option value="9:16">9:16 portrait</option><option value="16:9">16:9 landscape</option></select></label>
        <label>Frame rate<select value={fields.frame_rate} onChange={event => update('frame_rate', event.target.value)}>{['24','30','25','60','50','15','12'].map(item => <option key={item}>{item}</option>)}</select></label>
        <label>Resolution<select value={fields.resolution} onChange={event => update('resolution', event.target.value)}>{['576p','448p','320p'].map(item => <option key={item}>{item}</option>)}</select></label>
        <label>Video style<input maxLength={300} placeholder="Natural light, gentle camera movement" value={fields.style} onChange={event => update('style', event.target.value)} /></label>
      </div>
      <div className="wide"><button className="memory-close" type="submit" disabled={saving || uploading}>{saving ? 'Saving…' : character ? 'Save character configuration' : 'Save character configuration'}</button></div>
      <div className="video-feedback" role="status" aria-live="polite">{feedback}</div>
    </form>
  </>
}
