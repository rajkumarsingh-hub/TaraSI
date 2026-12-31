import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'
import VideoGenerationPipeline, { type VideoFrameProgress, type VideoOperationEvent, type VideoPipelineStep } from './VideoGenerationPipeline'
import MediaVideoPlayer from './MediaVideoPlayer'
import MediaThumbnail from './MediaThumbnail'
import { copyCharacterText, emptyIdentity, identityBrief, identityPlaceholders, identityLabels, resolveIdentity, type IdentityFields, type IdentityKey } from './characterIdentity'
import CharacterVisualStylePicker, { characterVisualStyle } from './CharacterVisualStylePicker'
import ImageGenerationPipeline, { type ImagePipelineState } from './ImageGenerationPipeline'
import './character-review.css'

type VoiceProfile = { age_years?: number | null; species?: string; gender?: string; direction?: string; language?: string }
type Character = {
  id: string; name: string; description: string; dialogue_style?: string; voice_name?: string
  voice_description?: string; video_guidance?: string; image_guidance?: string
  video_specs?: Record<string, string>; reference_images?: string[]; reference_video?: string
  reference_inference?: 'video' | 'audio' | 'both'; voice_reference_video_id?: string
  generated_media_id?: string
  character_image_id?: string
  storyboard_style?: string
  voice_profile?: VoiceProfile; voice_language?: string
  identity_fields?: IdentityFields
}
type Voice = { name: string; engine_voice?: string; installed?: boolean; locale?: string }
type CharacterVideoPipeline = { progress: string; percent: number; steps: VideoPipelineStep[]; elapsed?: number; remaining?: number | null; frames?: VideoFrameProgress; operation?: string; operationLog?: VideoOperationEvent[]; complete?: boolean; running?: boolean }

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
  const [busyCharacters, setBusyCharacters] = useState<string[]>([])
  const busy = Boolean(character && busyCharacters.includes(character.id))
  const setCharacterBusy = (id: string, running: boolean) => setBusyCharacters(current =>
    running ? (current.includes(id) ? current : [...current, id]) : current.filter(item => item !== id))
  const [videoJobs, setVideoJobs] = useState<Record<string, string>>({})
  const [cancelingVideoIds, setCancelingVideoIds] = useState<string[]>([])
  const [editing, setEditing] = useState(false)
  const [imageJob, setImageJob] = useState('')
  const [imagePipeline, setImagePipeline] = useState<ImagePipelineState | null>(null)
  const [voicePreview, setVoicePreview] = useState<'idle' | 'loading' | 'playing' | 'ready'>('idle')
  const [voiceError, setVoiceError] = useState('')
  const [voiceDialogue, setVoiceDialogue] = useState('')
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const previewUrl = useRef('')
  const previewRequest = useRef<AbortController | null>(null)
  useEffect(() => {
    setVoicePreview('idle')
    setVoiceError('')
    setVoiceDialogue('')
    return () => {
      previewRequest.current?.abort()
      audioRef.current?.pause()
      if (previewUrl.current) URL.revokeObjectURL(previewUrl.current)
      previewUrl.current = ''
    }
  }, [character?.id, character?.voice_name, character?.voice_reference_video_id, character?.voice_profile, character?.video_guidance, character?.image_guidance])
  const [pipelines, setPipelines] = useState<Record<string, CharacterVideoPipeline>>({})
  const setPipeline = (id: string, value: CharacterVideoPipeline | null | ((current: CharacterVideoPipeline | undefined) => CharacterVideoPipeline | null)) =>
    setPipelines(current => {
      const next = typeof value === 'function' ? value(current[id]) : value
      if (!next) { const copy = { ...current }; delete copy[id]; return copy }
      return { ...current, [id]: next }
    })
  const pipelineTimers = useRef(new Map<string, number>())
  useEffect(() => () => { for (const timer of pipelineTimers.current.values()) window.clearTimeout(timer) }, [])
  useEffect(() => {
    const generate = () => { if (character) void generateImage() }
    mount.addEventListener('tara:character-generate-image', generate)
    return () => mount.removeEventListener('tara:character-generate-image', generate)
  })
  if (!character) return null
  const pipeline = pipelines[character.id]
  const previewVoice = async () => {
    if (voicePreview === 'loading') {
      previewRequest.current?.abort()
      setVoicePreview('idle')
      return
    }
    if (voicePreview === 'playing' && audioRef.current) {
      audioRef.current.pause()
      setVoicePreview('ready')
      return
    }
    setVoiceError('')
    try {
      let audio = audioRef.current
      if (!previewUrl.current || !audio) {
        setVoicePreview('loading')
        const controller = new AbortController()
        previewRequest.current = controller
        const response = await fetch('/api/video/characters/voice-preview', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id: character.id }), signal: controller.signal,
        })
        const result = await response.json()
        if (!response.ok) throw new Error(result.error || 'Could not preview this voice.')
        if (controller.signal.aborted) return
        const bytes = Uint8Array.from(atob(result.audio_base64), c => c.charCodeAt(0))
        previewUrl.current = URL.createObjectURL(new Blob([bytes], { type: 'audio/wav' }))
        setVoiceDialogue(result.dialogue || '')
        audio = audioRef.current
        if (!audio) throw new Error('Audio player is unavailable.')
        audio.src = previewUrl.current
      }
      if (audio.ended) audio.currentTime = 0
      await audio.play()
      setVoicePreview('playing')
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') return
      setVoicePreview(previewUrl.current ? 'ready' : 'idle')
      setVoiceError(errorMessage(error))
    } finally { previewRequest.current = null }
  }
  const edit = () => setEditing(true)
  const generateVideo = async () => {
    if (busy) return
    setCharacterBusy(character.id, true)
    setFeedback('Starting the tracked character video job…')
    setPipeline(character.id, { progress: 'Starting the tracked character video job…', percent: 2, steps: [], operation: 'Starting the tracked character video job…', running: true })
    const oldTimer = pipelineTimers.current.get(character.id)
    if (oldTimer !== undefined) window.clearTimeout(oldTimer)
    try {
      const startedResponse = await fetch('/api/video/characters/generate', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: character.id }),
      })
      const started = await startedResponse.json()
      if (!startedResponse.ok) throw new Error(started.error || 'Character video generation could not start.')
      setVideoJobs(current => ({ ...current, [character.id]: started.job_id }))
      let status = ''
      while (status !== 'complete' && status !== 'failed' && status !== 'cancelled') {
        await new Promise(resolve => window.setTimeout(resolve, 750))
        const response = await fetch(`/api/video/jobs/${encodeURIComponent(started.job_id)}`, { cache: 'no-store' })
        const job = await response.json()
        if (!response.ok) throw new Error(job.error || 'Character video status is unavailable.')
        status = job.status || ''
        setFeedback(job.progress || 'Generating the character video…')
        setPipeline(character.id, { progress: job.progress || 'Generating the character video…', percent: Number(job.progress_percent || 0), steps: Array.isArray(job.pipeline_steps) ? job.pipeline_steps : [], elapsed: typeof job.elapsed_seconds === 'number' ? job.elapsed_seconds : undefined, remaining: typeof job.estimated_remaining_seconds === 'number' ? job.estimated_remaining_seconds : null, operation: job.current_operation, operationLog: Array.isArray(job.operation_log) ? job.operation_log : [], frames: job.frame_progress && typeof job.frame_progress === 'object' ? job.frame_progress as VideoFrameProgress : undefined, running: !['complete', 'failed', 'cancelled'].includes(status) })
        if (status === 'cancelled') throw new Error('Character video generation cancelled.')
        if (status === 'failed') throw new Error(job.progress || 'Character video generation did not finish.')
      }
      setPipeline(character.id, current => current ? { ...current, percent: 100, remaining: 0, complete: true, running: false, steps: current.steps.map(step => ({ ...step, status: 'complete' })) } : null)
      const response = await fetch('/api/video/characters', { cache: 'no-store' })
      const result = await response.json()
      const updated = (result.characters || []).find((item: Character) => item.id === character.id) as Character | undefined
      if (updated) setCharacter(updated)
      mount.dispatchEvent(new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)('tara:video-character-display', { detail: { character: updated || character } }))
      dispatchBridgeEvent(mount.ownerDocument, 'tara:video-character-list-refresh-request')
      setFeedback('Character video generated.')
      pipelineTimers.current.set(character.id, window.setTimeout(() => setPipeline(character.id, null), 5000))
    } catch (error) {
      const message = errorMessage(error)
      setFeedback(message)
      setPipeline(character.id, current => current ? { ...current, progress: message, running: false, steps: current.steps.map(step => step.status === 'active' ? { ...step, status: message.includes('cancelled') ? 'cancelled' : 'failed' } : step) } : null)
      pipelineTimers.current.set(character.id, window.setTimeout(() => setPipeline(character.id, null), 5000))
    } finally {
      setCharacterBusy(character.id, false)
      setVideoJobs(current => { const next = { ...current }; delete next[character.id]; return next })
      setCancelingVideoIds(current => current.filter(id => id !== character.id))
    }
  }
  const cancelVideoGeneration = async () => {
    const jobId = videoJobs[character.id]
    if (!jobId || cancelingVideoIds.includes(character.id)) return
    setCancelingVideoIds(current => [...current, character.id])
    try {
      const response = await fetch(`/api/video/jobs/${encodeURIComponent(jobId)}/cancel`, { method: 'POST' })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not cancel character video generation.')
      setFeedback(result.progress || 'Cancelling character video generation…')
    } catch (error) {
      setCancelingVideoIds(current => current.filter(id => id !== character.id))
      setFeedback(errorMessage(error))
    }
  }
  const generateImage = async () => {
    setCharacterBusy(character.id, true)
    setImagePipeline({ status: 'running', stage: 'prepare', progress_percent: 2,
      pipeline_steps: [{ id: 'prepare', label: 'Prepare character and settings', status: 'active' }] })
    setFeedback('Generating character reference image…')
    try {
      const response = await fetch('/api/image-studio/generate', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ character_id: character.id }) })
      const started = await response.json()
      if (!response.ok) throw new Error(started.error || 'Character image could not start.')
      setImageJob(started.id)
      setImagePipeline(started)
      let status = started.status
      let note = ''
      while (status === 'running' || status === 'cancelling') {
        await new Promise(resolve => window.setTimeout(resolve, 750))
        const progress = await fetch('/api/image-studio/jobs/' + encodeURIComponent(started.id), { cache: 'no-store' })
        const job = await progress.json()
        if (!progress.ok) throw new Error(job.error || 'Character image status is unavailable.')
        status = job.status
        setImagePipeline(job)
        if (typeof job.note === 'string') note = job.note
        if (job.stage) setFeedback(job.stage + '…')
        if (status === 'failed' || status === 'cancelled') throw new Error(job.error || 'Character image generation stopped.')
        if (status === 'complete' && job.note) setFeedback(job.note)
      }
      const list = await fetch('/api/video/characters', { cache: 'no-store' })
      const result = await list.json()
      if (!list.ok) throw new Error(result.error || 'Character could not be refreshed.')
      const updated = (result.characters || []).find((item: Character) => item.id === character.id) as Character | undefined
      if (updated) {
        setCharacter(updated)
        mount.dispatchEvent(new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)('tara:video-character-display', { detail: { character: updated } }))
      }
      dispatchBridgeEvent(mount.ownerDocument, 'tara:video-character-list-refresh-request')
      setFeedback('Character portrait saved.' + (note ? ' ' + note : ''))
    } catch (error) {
      setFeedback(errorMessage(error))
      setImagePipeline(current => current && ['running', 'cancelling'].includes(current.status)
        ? { ...current, status: 'failed', error: errorMessage(error) } : current)
    }
    finally { setCharacterBusy(character.id, false); setImageJob('') }
  }
  const cancelImage = async () => {
    try {
      const response = await fetch('/api/image-studio/jobs/' + encodeURIComponent(imageJob) + '/cancel', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not cancel generation.')
      setImagePipeline(result)
      setFeedback('Cancelling character image generation…')
    } catch (error) { setFeedback(errorMessage(error)) }
  }
  const specs = character.video_specs || {}
  const images = character.character_image_id ? [character.character_image_id] : []
  const style = characterVisualStyle(character)
  const profile = character.voice_profile || {}
  const age = typeof profile.age_years === 'number' ? `${profile.age_years} years` : ''
  const language = character.voice_language || profile.language || ''
  const referenceReady = Boolean(character.voice_reference_video_id || character.reference_video || character.reference_images?.length)
  const generatingVideo = Boolean(videoJobs[character.id])
  const scriptPreview = (character.video_guidance || character.image_guidance || '').trim()
  return <>
    <button type="button" className="studio-character-back" onClick={() => { setEditing(false); setCharacterScreen(mount.ownerDocument, 'gallery') }}>← Characters</button>
    <div className="character-review">
      <header className="character-profile-top">
        <div className="character-profile-media">
          <div className="character-review-image">{images.length
            ? <MediaThumbnail id={images[0]} kind="image" alt={`${character.name} generated portrait`} />
            : <div className="character-review-empty"><span>◇</span><small>Portrait pending</small></div>}</div>
          <button type="button" className="character-voice-preview" onClick={() => void previewVoice()}
            disabled={!character.voice_name && !character.voice_reference_video_id} aria-label={voicePreview === 'playing' ? 'Pause voice preview' : 'Voice preview'}>
            <span aria-hidden="true">{voicePreview === 'playing' ? 'Ⅱ' : '▶'}</span>
            {voicePreview === 'loading' ? 'Cancel preview' : voicePreview === 'playing' ? 'Pause preview' : 'Voice preview'}
          </button>
          <audio ref={audioRef} controls={Boolean(voiceError && previewUrl.current)} onEnded={() => setVoicePreview('ready')}
            onPause={() => setVoicePreview(current => current === 'playing' ? 'ready' : current)} onPlay={() => setVoicePreview('playing')} />
          {voiceError && <small role="alert">{voiceError}</small>}
        </div>
        <div className="character-profile-summary">
          <div className="character-editor-eyebrow">CHARACTER STUDIO / PROFILE</div>
          <h2>{character.name}</h2>
          <div className="character-review-tags" aria-label="Character summary">
            {age && <span>{age}</span>}{profile.gender && <span>{profile.gender}</span>}
            {language && <span>{language}</span>}<span>{style}</span>
            <span>{specs.aspect_ratio || '9:16'} · {specs.resolution || '576p'}</span>
            <span>{editing ? 'Editing' : 'Read only'}</span></div>
          <div className="character-profile-status" aria-label="Character readiness">
            <span className={referenceReady ? 'is-ready' : 'is-missing'}>{referenceReady ? 'Reference ready' : 'Reference missing'}</span>
            <span className={character.generated_media_id ? 'is-ready' : 'is-missing'}>{generatingVideo ? 'Video generating' : character.generated_media_id ? 'Video ready' : 'No video yet'}</span>
            <span className={character.voice_name || character.voice_reference_video_id ? 'is-ready' : 'is-missing'}>{character.voice_reference_video_id ? 'Cloned voice' : character.voice_name ? `Voice: ${character.voice_name}` : 'Voice not selected'}</span>
          </div>
          {character.voice_description && <p className="character-profile-voice-note">{character.voice_description}</p>}
          {voiceDialogue && <details className="character-preview-dialogue"><summary>Preview dialogue</summary><p>{voiceDialogue}</p></details>}
          {scriptPreview && <details className="character-preview-dialogue"><summary>Video script / guidance</summary><p>{scriptPreview}</p></details>}
          <div className="studio-character-actions">
            {(!character.character_image_id || editing) && <button type="button" className="video-secondary" disabled={busy} onClick={() => void generateImage()}>{character.character_image_id ? 'Regenerate image' : 'Generate image'}</button>}
            {!editing && <>
              {imageJob && <button type="button" className="video-secondary" onClick={() => void cancelImage()}>Cancel image generation</button>}
              <button type="button" className="video-secondary" disabled={busy} onClick={edit}>Edit Configuration</button>
            </>}
          </div>
        </div>
        <section className="character-profile-video-panel" aria-label="Character video">
          {character.generated_media_id
            ? <MediaVideoPlayer className="character-profile-video" source={mediaUrl(character.generated_media_id)} label={`${character.name} generated video`} />
            : <div className="character-profile-video-empty" role="status"><span aria-hidden="true">▶</span>
              <strong>{generatingVideo ? 'Generating character video' : 'No character video yet'}</strong>
              <small>{generatingVideo ? (pipeline?.progress || 'Tara is generating this video.') : 'Generate a video to preview voice, movement and lip-sync here.'}</small></div>}
          {generatingVideo && pipeline && <div className="character-profile-progress" role="progressbar" aria-label="Video generation progress"
            aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(pipeline.percent)}>
            <span style={{ width: `${Math.max(0, Math.min(100, pipeline.percent))}%` }} /></div>}
          {!editing && <div className="character-profile-video-actions">
            <button type="button" className="video-submit" disabled={(busy && !generatingVideo) || cancelingVideoIds.includes(character.id)}
              onClick={() => generatingVideo ? void cancelVideoGeneration() : void generateVideo()}>
              {cancelingVideoIds.includes(character.id) ? 'Cancelling…' : generatingVideo ? 'Cancel generation' : character.generated_media_id ? 'Regenerate video' : 'Generate video'}</button>
            {character.generated_media_id && <a className="video-secondary character-download" href={mediaUrl(character.generated_media_id)}
              download={`${character.name}-character-video.mp4`}>Download</a>}
          </div>}
        </section>
      </header>
      {pipeline && <VideoGenerationPipeline characterVideo progress={pipeline.progress} progressPercent={pipeline.percent} steps={pipeline.steps} frameProgress={pipeline.frames} currentOperation={pipeline.operation} elapsedSeconds={pipeline.elapsed} estimatedRemainingSeconds={pipeline.remaining} operationLog={pipeline.operationLog} itemId={character.id} activity="character_video" complete={pipeline.complete} running={pipeline.running} />}
      {imagePipeline && <ImageGenerationPipeline job={imagePipeline} />}
      <VideoCharacterEditor key={character.id + (editing ? '-edit' : '-view')} mount={mount} reviewCharacter={character}
        editing={editing} onCancel={() => setEditing(false)} onSaved={saved => {
          setCharacter(saved); setEditing(false); setFeedback('Character configuration saved.')
          dispatchBridgeEvent(mount.ownerDocument, 'tara:video-character-list-refresh-request')
        }} />
    </div>
    <div className="video-feedback" role="status" aria-live="polite">{feedback}</div>
  </>
}

type CharacterFields = {
  name: string; description: string; dialogue_style: string; voice_name: string; voice_description: string; voice_language: string
  video_guidance: string; aspect_ratio: string; frame_rate: string; resolution: string; style: string; storyboard_style: string
}
type UploadItem = { id: string; filename: string; kind: 'image' | 'video' }
const defaultVideoGuidance = 'Already mid-stride at the first frame, walk continuously at a steady natural pace without stopping, full body visible, facing slightly toward the camera. Keep the same face, skin complexion, outfit and proportions throughout. Dialogue: Hi friends, hope you are doing well! Please let me know how can I help you in creating your animated videos using AI. I will be happy to play the role.'
const emptyFields: CharacterFields = { name: '', description: '', dialogue_style: '', voice_name: '', voice_description: '', voice_language: 'en', video_guidance: defaultVideoGuidance, aspect_ratio: '9:16', frame_rate: '24', resolution: '576p', style: '', storyboard_style: 'cinematic' }

function fieldsFor(character?: Character): CharacterFields {
  const specs = character?.video_specs || {}
  return {
    name: character?.name || '', description: character?.description || '', dialogue_style: character?.dialogue_style || '',
    voice_name: character?.voice_name || '', voice_description: character?.voice_description || '',
    voice_language: character?.voice_language || character?.voice_profile?.language || 'en',
    video_guidance: character?.video_guidance || character?.image_guidance || defaultVideoGuidance,
    aspect_ratio: specs.aspect_ratio || '9:16', frame_rate: specs.frame_rate || '24', resolution: specs.resolution || '576p', style: specs.style || '',
    storyboard_style: character ? characterVisualStyle(character) : 'cinematic',
  }
}

const voiceDirections = ['Warm and friendly', 'Bright and energetic', 'Calm and reassuring', 'Low and steady', 'Playful and expressive', 'Soft and thoughtful', 'Confident and clear', 'Gentle and measured']
const identityGroups: { title: string; keys: IdentityKey[] }[] = [
  { title: 'Appearance', keys: ['name', 'scope', 'proportions', 'face', 'eyes', 'hair', 'forehead'] },
  { title: 'Wardrobe and colors', keys: ['clothing', 'accessories', 'palette'] },
  { title: 'Expression and continuity', keys: ['expression', 'continuity', 'pose'] },
]
const reviewDescriptions = {
  appearance: 'Shape the face, hair and proportions that identify this character.',
  wardrobe: 'Keep clothing, accessories and colors consistent across scenes.',
  performance: 'Describe expressions, natural poses and details to preserve or avoid.',
  voice: 'Choose the voice and delivery used whenever the character speaks.',
  video: 'Set the guidance and output settings for an optional character video.',
}

export function VideoCharacterEditor({ mount, reviewCharacter, editing = false, onCancel, onSaved }: {
  mount: HTMLElement; reviewCharacter?: Character; editing?: boolean; onCancel?: () => void; onSaved?: (character: Character) => void
}) {
  const readOnly = !!reviewCharacter && !editing
  const [character, setCharacter] = useState<Character | null>(reviewCharacter || null)
  const [fields, setFields] = useState(() => reviewCharacter ? fieldsFor(reviewCharacter) : emptyFields)
  const [identity, setIdentity] = useState<IdentityFields>(() => reviewCharacter?.identity_fields || emptyIdentity())
  const [structured, setStructured] = useState(!reviewCharacter || !!reviewCharacter.identity_fields)
  const [voiceTraits, setVoiceTraits] = useState<VoiceProfile>(() => reviewCharacter?.voice_profile || {})
  const [reviewTab, setReviewTab] = useState<'appearance' | 'wardrobe' | 'performance' | 'voice' | 'video'>('appearance')
  const [images, setImages] = useState<string[]>(() => (reviewCharacter?.reference_images || []).slice(0, 5))
  const [video, setVideo] = useState(reviewCharacter?.reference_video || '')
  const [inference, setInference] = useState<'video' | 'audio' | 'both'>(reviewCharacter?.reference_inference || 'both')
  const [voices, setVoices] = useState<Voice[]>([])
  const [feedback, setFeedback] = useState('')
  const [saving, setSaving] = useState(false)
  const [conflict, setConflict] = useState<{ id: string; generate: boolean } | null>(null)
  const [uploading, setUploading] = useState(false)
  const nameInput = useRef<HTMLInputElement>(null)
  const imageInputs = useRef<Array<HTMLInputElement | null>>([])
  const videoInput = useRef<HTMLInputElement>(null)
  const sessionUploads = useRef<string[]>([])

  useEffect(() => {
    const setup = (event: Event) => {
      const detail = (event as CustomEvent<{ character?: Character; style?: string }>).detail
      const value = detail?.character || null
      setCharacter(value)
      setFields({ ...fieldsFor(value || undefined), ...(!value && detail?.style ? { storyboard_style: detail.style } : {}) })
      setIdentity(value?.identity_fields || emptyIdentity())
      setStructured(!value || !!value.identity_fields)
      setVoiceTraits(value?.voice_profile || {})
      setReviewTab('appearance')
      setImages((value?.reference_images || []).slice(0, 5))
      setVideo(value?.reference_video || '')
      setInference(value?.reference_inference || 'both')
      setFeedback('')
      setSaving(false)
      setConflict(null)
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

  const update = (key: keyof CharacterFields, value: string) => {
    setConflict(null)
    setFields(previous => ({ ...previous, [key]: value }))
  }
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
    if (onCancel) { onCancel(); return }
    if (character) {
      mount.ownerDocument.getElementById('videoCharacterDetailsMount')?.dispatchEvent(new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)('tara:video-character-display', { detail: { character } }))
      setCharacterScreen(mount.ownerDocument, 'details')
    } else setCharacterScreen(mount.ownerDocument, 'gallery')
  }

  const saveCharacter = async (generate: boolean, replaceId?: string) => {
    if (saving || uploading || readOnly) return
    if (structured && (!resolveIdentity(identity).name || !identityBrief(identity))) { setFeedback('Enter this character’s name and at least one identity detail. Empty fields are not filled from another character.'); return }
    setSaving(true)
    setConflict(null)
    setFeedback('Saving character configuration…')
    try {
      const response = await fetch('/api/video/characters', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          id: replaceId || character?.id || '', name: structured ? resolveIdentity(identity).name : fields.name,
          description: structured ? identityBrief(identity) : fields.description,
          ...(structured ? { identity_fields: resolveIdentity(identity) } : {}),
          dialogue_style: fields.dialogue_style,
          voice_name: (voiceTraits.age_years != null && voiceTraits.age_years <= 12 &&
            ['Alex', 'Daniel', 'Rishi', 'Aman', 'Samantha', 'Karen', 'Moira', 'Tessa', 'Lekha', 'Kathy', 'Fred', 'Ralph']
              .includes(fields.voice_name.split(' (')[0])) ? '' : fields.voice_name,
          voice_description: fields.voice_description, video_guidance: fields.video_guidance,
          voice_language: fields.voice_language,
          voice_profile: { ...voiceTraits, language: fields.voice_language },
          storyboard_style: fields.storyboard_style,
          character_image_id: character?.character_image_id || '',
          video_specs: { aspect_ratio: fields.aspect_ratio, frame_rate: fields.frame_rate, resolution: fields.resolution, style: fields.style },
          reference_images: images.filter(Boolean), reference_video: video, reference_inference: inference,
        }),
      })
      const result = await response.json()
      if (response.status === 409 && result.existing_character_id) {
        if (!character) setConflict({ id: result.existing_character_id, generate })
        throw new Error(character ? 'Another character has this name and style. Change the name or visual style.' :
          'This name and visual style already exist. Change the name or replace the existing configuration.')
      }
      if (!response.ok) throw new Error(result.error || 'Character was not saved.')
      const saved = result.character as Character
      setCharacter(saved)
      setFields(fieldsFor(saved))
      sessionUploads.current = []
      if (onSaved) { onSaved(saved); return }
      mount.ownerDocument.getElementById('videoCharacterList')?.dispatchEvent(
        new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)('tara:character-gallery-style', {
          detail: { style: characterVisualStyle(saved) },
        }))
      setCharacterScreen(mount.ownerDocument, 'details')
      mount.ownerDocument.getElementById('videoCharacterDetailsMount')?.dispatchEvent(new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)('tara:video-character-display', { detail: { character: saved } }))
      dispatchBridgeEvent(mount.ownerDocument, 'tara:video-character-list-refresh-request')
      setFeedback('Character configuration saved.')
      if (generate) {
        requestAnimationFrame(() => mount.ownerDocument.getElementById('videoCharacterDetailsMount')?.dispatchEvent(
          new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)('tara:character-generate-image')))
      }
    } catch (error) { setFeedback(`Character was not saved. ${error instanceof Error ? error.message : String(error)}`) }
    finally { setSaving(false) }
  }
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const generate = (event.nativeEvent as SubmitEvent).submitter?.getAttribute('value') === 'generate'
    void saveCharacter(generate)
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
    {!reviewCharacter && <button type="button" className="studio-character-back" onClick={cancel} disabled={saving || uploading}>← Cancel</button>}
    {!reviewCharacter && <header className="character-editor-header"><div className="character-editor-eyebrow">CHARACTER STUDIO</div>
      <h2>{character ? `Edit ${character.name}` : 'Create a character'}</h2>
      <p>Define a reusable appearance and voice for images and videos.</p></header>}
    <form className={`video-form studio-character-form ${readOnly ? 'character-readonly' : ''}`} id={reviewCharacter ? undefined : 'videoCharacterForm'} onSubmit={submit} onChange={() => setConflict(null)}>
      <fieldset disabled={readOnly} className="character-editor-rail">
      <div className="character-editor-rail-heading"><span>CHARACTER PROFILE</span>
        <strong>{structured ? resolveIdentity(identity).name : fields.name || 'Untitled character'}</strong>
        <small>Appearance and voice reference</small></div>
      <section className="character-form-section character-form-style-picker"><strong>Visual style</strong>
        <CharacterVisualStylePicker value={characterVisualStyle({ storyboard_style: fields.storyboard_style })}
          onChange={style => update('storyboard_style', style)} /></section>
      <section className="character-form-section studio-character-upload-section" aria-label="Character references">
        <strong>References</strong><p>First image guides identity. Add up to five images and one video.</p><div className="studio-character-upload-grid">
          {Array.from({ length: 5 }, (_, index) => {
            const id = images[index]
            return <div className="studio-character-upload-wrap" key={`image-${index}`}>
              <button type="button" className={`studio-character-upload-frame ${id ? 'has-media' : ''}`} onClick={() => imageInputs.current[index]?.click()} aria-label={id ? `Replace character image ${index + 1}` : `Add character image ${index + 1}`} disabled={uploading}>
                {id ? <MediaThumbnail id={id} kind="image" alt={`Character reference ${index + 1}`} /> : <><span>+</span><small>Image {index + 1}</small></>}
              </button>
              {id && <small className="character-reference-label">Image {index + 1}</small>}
              {id && <button type="button" className="studio-character-remove-media" aria-label={`Remove character image ${index + 1}`} onClick={() => removeImage(id)}>×</button>}
              <input ref={element => { imageInputs.current[index] = element }} type="file" accept="image/*" hidden onChange={handleImage(index)} />
            </div>
          })}
          <div className="character-video-inference">
          <div className={`studio-character-upload-wrap ${fields.aspect_ratio === '16:9' ? 'landscape' : ''}`}>
            <button type="button" className={`studio-character-upload-frame studio-character-video-frame ${video ? 'has-media' : ''}`} onClick={() => videoInput.current?.click()} aria-label={video ? 'Replace character video' : 'Add character video'} disabled={uploading}>
              {video ? <MediaThumbnail id={video} kind="video" alt="Character video thumbnail" /> : <><span>+</span><small>Video</small></>}
            </button>
            {video && <small className="character-reference-label">Video</small>}
            {video && <button type="button" className="studio-character-remove-media" aria-label="Remove character video" onClick={clearVideo}>×</button>}
            <input ref={videoInput} type="file" accept="video/*" hidden onChange={videoChange} />
          </div>
          <div className="character-inference-options" role="radiogroup" aria-label="Infer from video">
            {([['video', 'Infer Video'], ['audio', 'Infer Audio'], ['both', 'Infer Both']] as const).map(([value, label]) =>
              <label key={value}><input type="radio" name={reviewCharacter ? 'review-video-inference' : 'video-inference'}
                value={value} checked={inference === value} onChange={() => setInference(value)} />{label}</label>)}
          </div>
          </div>
        </div>
      </section>
      </fieldset>
      <div className="character-editor-workspace">
        <nav className="character-review-tabs" aria-label="Character specifications">
          {([['appearance', 'Appearance'], ['wardrobe', 'Wardrobe'], ['performance', 'Performance'], ['voice', 'Voice'], ['video', 'Video']] as const).map(([key, label]) =>
            <button type="button" key={key} aria-current={reviewTab === key ? 'page' : undefined} onClick={() => setReviewTab(key)}>{label}</button>)}
        </nav>
        <div className="character-editor-panel">
          <header className="character-panel-heading">
            <div><div className="character-editor-eyebrow">SPECIFICATIONS</div>
              <h3>{reviewTab[0].toUpperCase() + reviewTab.slice(1)}</h3>
              <p>{reviewDescriptions[reviewTab]}</p></div>
          <button type="button" className="character-copy-brief" title="Copy Character Brief" aria-label="Copy Character Brief" onClick={() => {
            const appearance = structured ? 'Character name: ' + resolveIdentity(identity).name + '\n' + identityBrief(identity)
              : 'Character name: ' + fields.name + '\nVisual identity: ' + fields.description
            void copyCharacterText([appearance, 'Visual style: ' + fields.storyboard_style,
              'Character voice: ' + (fields.voice_name || 'Tara chooses on save'),
              'Voice direction: ' + fields.voice_description, 'Dialogue style: ' + fields.dialogue_style,
              'Video guidance: ' + fields.video_guidance,
              'Video: ' + fields.aspect_ratio + ', ' + fields.resolution + ', ' + fields.frame_rate + ' fps. ' + fields.style].join('\n'))
              .then(() => setFeedback('Character brief copied.')).catch(() => setFeedback('Could not copy the brief.'))
          }}><svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true">
            <rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>
          </svg></button>
          </header>
      <fieldset disabled={readOnly} className="character-spec-fields">
      {(reviewTab === 'appearance' || reviewTab === 'wardrobe' || reviewTab === 'performance') && (structured ? <>
        <section className="character-form-section">
        {reviewTab === 'appearance' && <p className="character-default-note">Empty fields stay unspecified; placeholders are examples only and are never saved.</p>}
        {identityGroups.filter((_, index) => index === (reviewTab === 'appearance' ? 0 : reviewTab === 'wardrobe' ? 1 : 2)).map(group => <div className="character-field-group" key={group.title}>
          <h3>{group.title}</h3><div className="character-identity-grid">
        {group.keys.map(key => <div key={key}>
          <label>{identityLabels[key]}{key === 'name'
            ? <input ref={nameInput} maxLength={80} placeholder={identityPlaceholders[key]} required value={identity[key]} onChange={e => setIdentity(current => ({ ...current, [key]: e.target.value }))} />
            : <textarea rows={4} maxLength={280} placeholder={identityPlaceholders[key]} value={identity[key]} onChange={e => setIdentity(current => ({ ...current, [key]: e.target.value }))} />}</label>
        </div>)}
        </div></div>)}</section>
      </> : reviewTab === 'appearance' ? <>
      <section className="character-form-section"><strong>Character identity</strong><div className="character-identity-grid">
      <label>Character name<input ref={nameInput} maxLength={80} required value={fields.name} onChange={event => update('name', event.target.value)} /></label>
      <label>Visual identity<textarea rows={4} maxLength={8000} required value={fields.description} onChange={event => update('description', event.target.value)} /></label>
      </div></section>
      </> : <section className="character-form-section"><p>This profile uses a single visual description. Edit it under Appearance.</p></section>)}
      {reviewTab === 'voice' && <section className="character-form-section"><strong>Voice and dialogue</strong>
      <p className="character-default-note">Age, species, gender, language and direction guide the local voice. A child (12 or under) automatically gets a young voice (Junior/Princess) instead of an adult voice; Hindi has no child voice on macOS, so a reference recording is needed for a true Hindi child voice. Preview the saved result above.</p>
      {video && inference !== 'video' && <p className="character-default-note">Voice source: reference video audio. Tara uses this reference for voice preview and character dialogue.</p>}
      {video && inference !== 'video' && <p className="character-default-note">Voice reference video is used to condition the character’s voice. The words spoken in a character video always come from Video → Video guidance.</p>}
      <div className="character-identity-grid">
      <label>Species<input maxLength={60} placeholder="Human, animal, robot…" value={voiceTraits.species || ''}
        onChange={e => setVoiceTraits(current => ({ ...current, species: e.target.value }))} /></label>
      <label>Age in years<input type="number" min="0" max="120" step="0.5" placeholder="Unspecified"
        value={voiceTraits.age_years ?? ''} onChange={e => setVoiceTraits(current => ({ ...current, age_years: e.target.value === '' ? null : Number(e.target.value) }))} /></label>
      <label>Gender<select value={voiceTraits.gender || 'unspecified'} onChange={e => setVoiceTraits(current => ({ ...current, gender: e.target.value }))}>
        {['unspecified', 'male', 'female', 'nonbinary'].map(value => <option key={value} value={value}>{value}</option>)}</select></label>
      <label>Voice language<select value={fields.voice_language} onChange={e => update('voice_language', e.target.value)}>
        <option value="en">English</option><option value="en-in">English (India)</option><option value="hi">Hindi</option></select></label>
      <label>Dialogue style<input maxLength={250} placeholder="Warm, curious, short sentences" value={fields.dialogue_style} onChange={event => update('dialogue_style', event.target.value)} /></label>
      <label>{video && inference !== 'video' ? 'Fallback system voice' : 'Character voice'}<select value={fields.voice_name} onChange={event => update('voice_name', event.target.value)}>
        <option value="">Tara chooses on save</option>{voices.map(voice => <option key={voice.engine_voice || voice.name} value={voice.engine_voice || voice.name}>{voice.name}{voice.locale ? ` · ${voice.locale}` : ''}</option>)}
      </select></label>
      <label className="character-voice-direction">Voice direction<select value={fields.voice_description} onChange={event => update('voice_description', event.target.value)}>
        <option value="">Choose a direction</option>{fields.voice_description && !voiceDirections.includes(fields.voice_description) && <option value={fields.voice_description}>{fields.voice_description}</option>}{voiceDirections.map(direction => <option key={direction}>{direction}</option>)}
      </select></label>
      </div></section>}
      {reviewTab === 'video' && <details open className="character-form-section character-video-settings"><summary>Optional video settings</summary>
      <label>Video guidance<textarea rows={4} maxLength={4000} placeholder="Describe movement for an optional character video" value={fields.video_guidance} onChange={event => update('video_guidance', event.target.value)} /></label>
      <div className="character-spec-group">
        <label>Aspect ratio<select value={fields.aspect_ratio} onChange={event => update('aspect_ratio', event.target.value)}><option value="9:16">9:16 portrait</option><option value="16:9">16:9 landscape</option></select></label>
        <label>Frame rate<select value={fields.frame_rate} onChange={event => update('frame_rate', event.target.value)}>{['24','30','25','60','50','15','12'].map(item => <option key={item}>{item}</option>)}</select></label>
        <label>Resolution<select value={fields.resolution} onChange={event => update('resolution', event.target.value)}>{['576p','448p','320p'].map(item => <option key={item}>{item}</option>)}</select></label>
        <label>Video style<input maxLength={300} placeholder="Natural light, gentle camera movement" value={fields.style} onChange={event => update('style', event.target.value)} /></label>
      </div></details>}
      </fieldset>
        </div>
      </div>
      {!readOnly && <div className="studio-character-actions character-editor-actions"><button className="memory-close" type="submit" value={reviewCharacter ? 'save' : 'generate'} disabled={saving || uploading}>{saving ? 'Saving…' : reviewCharacter ? 'Save changes' : 'Generate character image'}</button>
        {!reviewCharacter && <button className="video-secondary" type="submit" value="save" disabled={saving || uploading}>Save character</button>}
        <button className="video-secondary" type="button" onClick={cancel} disabled={saving || uploading}>Cancel</button></div>}
      <div className="video-feedback" role="status" aria-live="polite">{feedback}</div>
      {conflict && <button type="button" className="video-secondary" disabled={saving || uploading}
        onClick={() => void saveCharacter(conflict.generate, conflict.id)}>
        {conflict.generate ? 'Update existing character and generate image' : 'Update existing character'}
      </button>}
    </form>
  </>
}
