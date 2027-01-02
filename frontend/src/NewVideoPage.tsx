import { lazy, Suspense, useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { invoke } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'
import { dispatchBridgeEvent } from './bridgeEvent'
import { binnedConversationIds, resolveConversationTitleConflictMessage } from './conversationTitleConflict'
import VideoGenerationPipeline, { type VideoFrameProgress, type VideoOperationEvent, type VideoPipelineStep, type VideoProcessingState, type VideoResourceSnapshot, type VideoReviewSummary, type VideoRunMetrics } from './VideoGenerationPipeline'
import VideoProjectSectionUpdate from './VideoProjectSectionUpdate'
import VideoFlowComparison from './VideoFlowComparison'
import VideoBriefReferences from './VideoBriefReferences'
import ParallelRecovery from './ParallelRecovery'
import MediaVideoPlayer from './MediaVideoPlayer'
import MediaThumbnail from './MediaThumbnail'
import { autoMapCast, castLocksMarker, castReplacements, genderMismatch, mappedCastPrompt, mappedStory, replaceCastText, type Character, type CharacterMapping, type StoryPlan } from './videoCastMapping'

// Code-split: only loaded when the user opens the storyboard studio.
const StoryboardStudio = lazy(() => import('./StoryboardStudio'))
import VideoSceneReview from './VideoSceneReview'
import SceneProductionProgress, { type ScenePipeline } from './SceneProductionProgress'
import { beginStudioActivity, trackVideoActivity } from './studioActivity'
import VideoStyleIcon from './VideoStyleIcon'
import { LoadingState } from './StateViews'
import cartoonThumbnail from './assets/video-styles/cartoon-3d.jpg'
import cinematicThumbnail from './assets/video-styles/stylized-3d.png'
import photoThumbnail from './assets/video-styles/photorealistic-3d.jpg'
import clayThumbnail from './assets/video-styles/claymation.jpg'
import comicThumbnail from './assets/video-styles/comic-book.jpg'
import stickThumbnail from './assets/video-styles/stick-figure.jpg'
import lineThumbnail from './assets/video-styles/line-art.jpg'
import whiteboardThumbnail from './assets/video-styles/whiteboard.jpg'
import handwritingThumbnail from './assets/video-styles/handwriting.jpg'
import explainerThumbnail from './assets/video-styles/animated-explainer.jpg'
import { effectiveAudioOptions, effectiveVoiceStyle, isStillNarrationStyle, readZoomDirection, stillNarrationVoiceStyles, zoomDirections, type ZoomDirection, stickCastModes, readStickCastMode, isStickFigureStyle, type StickCastMode, stickPalettes, readStickPalette, type StickPalette, voicePresets, readVoicePreset, type VoicePreset, stickRenderModes, readStickRenderMode, type StickRenderMode, stickCaptionFormats, readStickCaptionFormat, type StickCaptionFormat } from './stillNarration'

const visualStyles = [
  { id: 'cinematic_cartoon_3d', label: 'Cartoon', description: 'Playful shapes and exaggerated expressions.' },
  { id: 'cinematic_stylized_3d', label: 'Cinematic', description: 'Designed shapes with polished cinematic lighting.' },
  { id: 'photorealistic_3d', label: 'Photorealistic', description: 'Natural materials and camera realism.' },
  { id: 'claymation', label: 'Claymation', description: 'Hand sculpted clay figures and textures.' },
  { id: 'comic_book', label: 'Comic book', description: 'Bold ink outlines and comic shading.' },
  { id: 'stick_figure', label: 'Stick figure animation', description: 'Choose 2D flat doodle or 2.5D clean layered stick animation — narration, no lip-sync.' },
  { id: 'line_art', label: 'Line art animation', description: 'Clean outlines with minimal shading.' },
  { id: 'whiteboard', label: 'Whiteboard animation', description: 'Drawings and notes revealed on a whiteboard.' },
  { id: 'handwriting', label: 'Handwriting animation', description: 'Handwritten strokes appearing on the page.' },
  { id: 'animated_explainer', label: 'Animated explainer', description: 'Illustrations, labels and diagrams that explain an idea.' },
] as const
type VisualStyle = typeof visualStyles[number]['id']
const styleThumbnails: Record<VisualStyle, string> = {
  cinematic_cartoon_3d: cartoonThumbnail, cinematic_stylized_3d: cinematicThumbnail,
  photorealistic_3d: photoThumbnail, claymation: clayThumbnail, comic_book: comicThumbnail,
  stick_figure: stickThumbnail, line_art: lineThumbnail, whiteboard: whiteboardThumbnail,
  handwriting: handwritingThumbnail, animated_explainer: explainerThumbnail,
}
const readVisualStyle = (value: unknown): VisualStyle => value === 'culinary_photorealistic_3d' ? 'photorealistic_3d'
  : value === 'culinary_stylized_3d' ? 'cinematic_stylized_3d'
  : visualStyles.find(style => style.id === value)?.id || 'cinematic_stylized_3d'
const videoFormats = [
  ['storytelling', 'Storytelling'], ['explainer', 'Explainer'], ['culinary', 'Culinary'],
  ['storyboard', 'Storyboard'], ['educational', 'Educational'], ['commercial', 'Commercial'],
  ['documentary', 'Documentary'], ['presentation', 'Presentation'],
] as const
type VideoFormat = typeof videoFormats[number][0]
const formatTooltips: Record<VideoFormat, string> = {
  storytelling: 'Stories with characters, scenes and events.',
  explainer: 'Teach concepts, processes and ideas.',
  culinary: 'Recipes, cooking demonstrations and food stories.',
  storyboard: 'Create and review individual scenes before animating them.',
  educational: 'Lessons, tutorials and demonstrations.',
  commercial: 'Product showcases, advertisements and promotions.',
  documentary: 'Present real places, people, events or subjects.',
  presentation: 'Present information through visuals, text and diagrams.',
}
const formatStyles: Record<VideoFormat, readonly VisualStyle[]> = {
  storytelling: ['cinematic_cartoon_3d', 'cinematic_stylized_3d', 'photorealistic_3d', 'claymation', 'comic_book', 'stick_figure', 'line_art'],
  explainer: ['whiteboard', 'stick_figure', 'line_art', 'handwriting', 'animated_explainer', 'cinematic_cartoon_3d'],
  culinary: ['photorealistic_3d', 'cinematic_stylized_3d', 'cinematic_cartoon_3d', 'claymation', 'animated_explainer'],
  storyboard: visualStyles.map(style => style.id),
  educational: ['whiteboard', 'animated_explainer', 'stick_figure', 'line_art', 'photorealistic_3d', 'handwriting'],
  commercial: ['photorealistic_3d', 'cinematic_stylized_3d', 'cinematic_cartoon_3d', 'claymation', 'comic_book'],
  documentary: ['photorealistic_3d', 'cinematic_stylized_3d', 'line_art', 'animated_explainer'],
  presentation: ['animated_explainer', 'whiteboard', 'handwriting', 'line_art'],
}
const readVideoFormat = (value: unknown, culinary: boolean): VideoFormat =>
  culinary ? 'culinary' : videoFormats.find(([id]) => id === value)?.[0] || 'storytelling'
const supportedStyle = (style: VisualStyle) => style !== 'whiteboard' && style !== 'handwriting'
const storyboardStyle = (style: VisualStyle) => ['cinematic_cartoon_3d', 'cinematic_stylized_3d', 'photorealistic_3d', 'comic_book'].includes(style)
const voiceStyles = [
  ['auto', 'Auto detect'], ['speech', 'Speech'], ['dialogue', 'Dialogue'],
  ['narration', 'Narration'], ['story', 'Storytelling'], ['poetry', 'Poetry'],
  ['rhyme', 'Nursery rhyme'], ['chant', 'Chant'], ['song', 'Song'], ['rap', 'Rap'],
] as const
type VoiceStyle = typeof voiceStyles[number][0]
const readVoiceStyle = (value: unknown): VoiceStyle => voiceStyles.find(([id]) => id === value)?.[0] || 'auto'
// Linear gain persisted in the project manifest; 1 keeps historical levels, 0 mutes.
const readVolume = (value: unknown): number =>
  typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 1.5 ? value : 1

function HelpHint({ id, label, children }: { id: string; label: string; children: string }) {
  const [open, setOpen] = useState(false)
  return <span className="cat-video-hint">
    <button type="button" aria-label={label} aria-expanded={open} aria-describedby={id}
      onClick={() => setOpen(value => !value)} onBlur={() => setOpen(false)}
      onKeyDown={event => { if (event.key === 'Escape') setOpen(false) }}>?</button>
    <span id={id} role="tooltip" className={open ? 'open' : ''}>{children}</span>
  </span>
}
function CharacterPortrait({ character, preview }: { character: Character; preview?: string }) {
  const image = preview || character.character_image_id || character.generated_media_id || character.reference_images?.[0]
  return image ? <MediaThumbnail id={image} kind={preview || character.character_image_id || character.reference_images?.[0] === image ? 'image' : 'video'}
    alt={character.name + ' preview'} className="cat-video-mapping-image" /> : <span className="cat-video-mapping-initial">{character.name.charAt(0).toUpperCase()}</span>
}

function CharacterMappingPanel({ story, mapping, library, activeRole, setActiveRole, change, styleLabel, styleId, previews, onPreview, openCharacters }: {
  story: StoryPlan; mapping: CharacterMapping; library: Character[]; activeRole: string | null
  setActiveRole: (role: string | null) => void; change: (role: string, id: string | null) => void
  styleLabel: string; styleId: string; previews: Record<string, string>; onPreview: (key: string, id: string) => void; openCharacters: () => void
}) {
  const previewRef = useRef(previews)
  const callbackRef = useRef(onPreview)
  previewRef.current = previews
  callbackRef.current = onPreview
  const [previewStatus, setPreviewStatus] = useState('')
  useEffect(() => {
    if (!activeRole) return
    setPreviewStatus('')
    let stopped = false
    let jobId = ''
    const usedIds = new Set(Object.entries(mapping).filter(([role]) => role !== activeRole).map(([, id]) => id))
    const prepare = async () => {
      try {
        for (const character of library.filter(item => !usedIds.has(item.id))) {
          const key = styleId + ':' + character.id
          if (stopped || previewRef.current[key]) continue
          setPreviewStatus('Preparing ' + character.name + ' in ' + styleLabel + '…')
          const started = await readResponse(await fetch('/api/image-studio/generate', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ character_id: character.id, mapping_preview_style: styleId }),
          }))
          jobId = String(started.id || '')
          if (stopped) break
          let job = started
          while (!stopped && (job.status === 'running' || job.status === 'cancelling')) {
            await new Promise(resolve => window.setTimeout(resolve, 800))
            if (stopped) break
            job = await readResponse(await fetch('/api/image-studio/jobs/' + encodeURIComponent(jobId), { cache: 'no-store' }))
          }
          if (stopped) break
          if (job.status !== 'complete' || !job.media?.id) throw new Error(job.error || 'Style preview unavailable.')
          callbackRef.current(key, String(job.media.id))
          jobId = ''
        }
        if (!stopped) setPreviewStatus('')
      } catch {
        if (!stopped) {
          setPreviewStatus('Style previews unavailable. Saved character images are shown where available.')
        }
      } finally {
        if (stopped && jobId) void fetch('/api/image-studio/jobs/' + encodeURIComponent(jobId) + '/cancel', { method: 'POST' }).catch(() => undefined)
      }
    }
    void prepare()
    return () => { stopped = true }
  }, [activeRole, styleId, styleLabel, library, mapping])
  useEffect(() => {
    if (!activeRole) return
    const handleKey = (event: KeyboardEvent) => { if (event.key === 'Escape') setActiveRole(null) }
    window.addEventListener('keydown', handleKey)
    return () => window.removeEventListener('keydown', handleKey)
  }, [activeRole, setActiveRole])
  const used = new Set(Object.entries(mapping).filter(([role]) => role !== activeRole).map(([, id]) => id).filter(Boolean))
  const available = library.filter(character => !used.has(character.id))
  return <section className="cat-video-card cat-video-mapping">
    <h3>Character mapping</h3>
    {story.characters.length ? <>
      <p>Match each story character to a saved character. Click a portrait to choose a different gallery character; the plan, references and voice update to that character.</p>
      <div className="cat-video-mapping-list">{story.characters.map(role => {
        const character = library.find(item => item.id === mapping[role.name])
        return <div className="cat-video-mapping-row" key={role.name}>
          <strong>{role.name}</strong><span className="cat-video-mapping-arrow" aria-hidden="true">→</span>
          <div className="cat-video-mapping-tile">
            {character ? <>
              <button type="button" className="cat-video-mapping-portrait" title={'Change ' + character.name} aria-label={'Change character for ' + role.name + ' (currently ' + character.name + ')'} onClick={() => setActiveRole(role.name)}><CharacterPortrait character={character} preview={previews[styleId + ':' + character.id]} /></button>
              <button type="button" className="cat-video-mapping-remove" aria-label={'Remove ' + character.name + ' mapping'} onClick={() => change(role.name, null)}>×</button>
            </> : <button type="button" className="cat-video-mapping-question" aria-label={'Choose character for ' + role.name} onClick={() => setActiveRole(role.name)}>?</button>}
          </div>
        </div>
      })}</div>
    </> : <p>No characters were identified in this plan.</p>}
    {activeRole && <div className="cat-video-mapping-backdrop" onMouseDown={event => { if (event.target === event.currentTarget) setActiveRole(null) }}>
      <div className="cat-video-mapping-dialog" role="dialog" aria-modal="true" aria-label={'Choose character for ' + activeRole}>
        <header><div><h3>Choose a character</h3><p>{activeRole} · {styleLabel}</p></div><button type="button" autoFocus aria-label="Close character picker" onClick={() => setActiveRole(null)}>×</button></header>
        {available.length ? <div className="cat-video-mapping-picker">{available.map(character => <button type="button" key={character.id}
          onClick={() => change(activeRole, character.id)}>
          <span className="cat-video-picker-portrait"><CharacterPortrait character={character} preview={previews[styleId + ':' + character.id]} /></span>
          <strong>{character.name}</strong><small>{character.description}</small>
        </button>)}</div> : <p>No available saved characters.</p>}
        {previewStatus && <p role="status">{previewStatus}</p>}
        <button type="button" className="cat-video-secondary" onClick={() => { setActiveRole(null); openCharacters() }}>Open Characters</button>
      </div>
    </div>}
  </section>
}
type Props = { mount: HTMLElement }
type Phase = 'brief' | 'review' | 'complete'
type GenerationStatus = 'idle' | 'running' | 'complete' | 'failed' | 'cancelled' | 'interrupted'
type ExecutionMode = 'auto' | 'current' | 'parallel' | 'fast'
type SceneQualification = {
  status: string
  serial_seconds: number | null
  parallel_seconds: number | null
  speed_gain_percent?: number
  serial_review_score: number | null
  parallel_review_score: number | null
  shared_reference: boolean
  audio_requested: boolean
  visual_pass: boolean
  audio_metrics_pass: boolean | null
  audio_strategy?: string
  narration_verified?: boolean
  lip_sync_diagnostic?: { status: string; face_coverage?: number; correlation?: number; offset_ms?: number }
  audio_score?: number | null
  assembled_audio_score?: number | null
  assembled_frame_count?: number
  benchmark_reused?: boolean
}
type MachineProfile = {
  profile: { hardware_fingerprint: string | null; benchmark_key: string | null }
  benchmark: { serial_seconds: number; parallel_seconds: number } | null
  hardware_changed: boolean
}
type QualificationStatus = { qualification: SceneQualification | null; machine_profile: MachineProfile }
type QualificationProgress = {
  request_id: string
  stage: string
  message: string
  percent: number | null
  remaining_seconds: number | null
  elapsed_seconds: number | null
}
function qualificationTime(seconds: number) {
  const minutes = Math.floor(seconds / 60)
  return minutes ? `${minutes}m ${Math.floor(seconds % 60)}s` : `${Math.floor(seconds)}s`
}
function readProcessing(value: Record<string, unknown> | null | undefined): VideoProcessingState | null {
  const mode = value?.processing_mode
  return mode === 'serial' || mode === 'parallel' || mode === 'idle'
    ? { mode, measuring: value?.processing_measuring === true } : null
}
const videoLanguageNames = new Intl.DisplayNames(['en'], { type: 'language' })
const videoLanguageLabel = (code: string) => videoLanguageNames.of(code) || code
function briefVideoFormat(text: string): { aspect?: string; duration?: string } {
  const ratio = text.match(/\b(9\s*:\s*16|16\s*:\s*9)\b/i)
  const aspect = ratio ? ratio[1].replace(/\s+/g, '')
    : /\b(?:portrait|vertical)\s+(?:video|format|reel)\b/i.test(text) ? '9:16'
    : /\b(?:landscape|horizontal)\s+(?:video|format)\b/i.test(text) ? '16:9' : undefined
  const n = '(\\d+(?:\\.\\d+)?)', unit = '(seconds?|secs?|s|minutes?|mins?|m)\\b'
  const patterns = [
    /^\s*OUTPUT:\s*(\d+(?:\.\d+)?)s\b/im,
    new RegExp('\\b(?:video\\s+)?(?:duration|length)\\s*(?:[:=]|of|is|should\\s+be)?\\s*' + n + '\\s*(?:[- ]?' + unit + ')?', 'i'),
    new RegExp('\\b' + n + '\\s*[- ]?' + unit + '\\s*(?:long\\s+)?(?:video|clip|reel|duration)\\b', 'i'),
    new RegExp('\\b(?:video|clip|reel)\\s+(?:of|lasting|for)\\s+' + n + '\\s*[- ]?' + unit, 'i'),
  ]
  if (aspect) patterns.push(new RegExp('(?:\\band\\s+|[,;]\\s*)' + n + '\\s*[- ]?' + unit + '(?=\\s*(?:$|[.,;\\n]))', 'i'))
  for (const pattern of patterns) {
    const match = text.match(pattern)
    if (match) return { aspect, duration: String(Number(match[1]) * (match[2]?.toLowerCase().startsWith('m') ? 60 : 1)) }
  }
  return { aspect }
}

async function readResponse<T = Record<string, any>>(response: Response): Promise<T> {
  const raw = await response.text()
  let result: Record<string, unknown> = {}
  try {
    const parsed: unknown = raw ? JSON.parse(raw) : {}
    if (parsed && typeof parsed === 'object') result = parsed as Record<string, unknown>
    else if (typeof parsed === 'string') result = { message: parsed }
  } catch {
    if (raw) result = { message: raw.slice(0, 500) }
  }
  if (!response.ok) {
    const detail = result.error || result.message || result.detail
    throw new Error(typeof detail === 'string' && detail.trim() ? detail : `Tara’s local service returned HTTP ${response.status} (${response.statusText || 'request failed'}).`)
  }
  return result as T
}

export default function NewVideoPage({ mount }: Props) {
  const [storyboard, setStoryboard] = useState(false)
  const [storyboardId, setStoryboardId] = useState('')
  const [inputMode, setInputMode] = useState<'topic' | 'video_prompt'>('topic')
  const [videoFormat, setVideoFormat] = useState<VideoFormat>('storytelling')
  const [visualStyle, setVisualStyle] = useState<VisualStyle>('cinematic_stylized_3d')
  const culinary = videoFormat === 'culinary'
  const requestStyle = visualStyle
  const directInput = inputMode === 'video_prompt'
  const stacked = false
  const styleLabel = visualStyles.find(style => style.id === visualStyle)!.label
  const category = 'cinematic' as const // Internal rule set; visual style and audio are independent.
  const [voiceStyle, setVoiceStyle] = useState<VoiceStyle>('auto')
  const [characters, setCharacters] = useState<Character[]>([])
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [charactersLoading, setCharactersLoading] = useState(true)
  const [charactersError, setCharactersError] = useState('')
  const [title, setTitle] = useState('')
  const [brief, setBrief] = useState('')
  const [directPrompt, setDirectPrompt] = useState('')
  const suppliedScript = directPrompt
  const [referenceVideoIds, setReferenceVideoIds] = useState<string[]>([])
  const [referenceImageIds, setReferenceImageIds] = useState<string[]>([])
  const [referenceCharacters, setReferenceCharacters] = useState<Record<string, string>>({})
  const episodeSourceId = referenceVideoIds[0] || ''
  const effectiveBrief = brief.trim() || (referenceVideoIds.length
    ? 'Analyze the uploaded videos in selection order and choose the next episode yourself. Continue from the ending of the last video with a new, coherent event. Preserve recurring characters, clothing, visual style and story continuity.'
    : '')
  const [episodeUploading, setEpisodeUploading] = useState(false)
  const [duration, setDuration] = useState('15')
  const [aspect, setAspect] = useState('16:9')
  const [fps, setFps] = useState('24')
  const [resolution, setResolution] = useState('576p')
  const requestedFormat: { aspect?: string; duration?: string } = inputMode === 'topic' ? briefVideoFormat(brief) : {}
  const outputAspect = inputMode === 'topic' ? requestedFormat.aspect || aspect : aspect
  const outputDuration = inputMode === 'topic' ? requestedFormat.duration || duration : duration
  const durationLimit = outputAspect === '9:16' ? 60 : 600
  const formatError = Number(outputDuration) > durationLimit || Number(outputDuration) < 1
    ? `For ${outputAspect}, choose a duration from 1 to ${durationLimit} seconds.` : ''
  const updateBrief = (value: string) => {
    setBrief(value)
    const format = briefVideoFormat(value)
    if (culinary) {
      const rate = value.match(/\b(\d{1,3})\s*fps\b/i)?.[1]
      const resolution = value.match(/\b(320p|448p|576p)\b/i)?.[1]
      if (rate && ['12', '15', '24', '25', '30', '50', '60'].includes(rate)) setFps(rate)
      if (resolution) setResolution(resolution.toLowerCase())
    }
    if (format.aspect) setAspect(format.aspect)
    if (format.duration) setDuration(format.duration)
    else if (format.aspect === '9:16') setDuration(current => String(Math.min(60, Number(current))))
    resetGenerated()
  }
  const [lipSyncEnabled, setLipSyncEnabled] = useState(true)
  const [narrationEnabled, setNarrationEnabled] = useState(false)
  const [ambientSoundEnabled, setAmbientSoundEnabled] = useState(true)
  const [narrationVolume, setNarrationVolume] = useState(1)
  const [ambienceVolume, setAmbienceVolume] = useState(1)
  const [zoomDirection, setZoomDirection] = useState<ZoomDirection>('alternate')
  // Image model mode: Klein multi-reference scenes, Z-Image only, or
  // hybrid (Z-Image master location reference + Klein scenes). Both
  // models are Apache-2.0 per the licence registry.
  const [imageMode, setImageMode] = useState<'klein' | 'z' | 'hybrid'>('klein')
  const [stickCastMode, setStickCastMode] = useState<StickCastMode>('single')
  const [stickPalette, setStickPalette] = useState<StickPalette>('black_white')
  const [stickRenderMode, setStickRenderMode] = useState<StickRenderMode>('2_5d')
  const [voicePreset, setVoicePreset] = useState<VoicePreset>('deep_narrator')
  const [stickCaptions, setStickCaptions] = useState(false)
  const [stickCaptionFormat, setStickCaptionFormat] = useState<StickCaptionFormat>('narration')
  const [stickHud, setStickHud] = useState(true)
  const [stickMusic, setStickMusic] = useState(true)
  // Still-image styles (comic book, line art, animated explainer) are
  // narrated stills with a zoom move: narration is required and lip-sync
  // never applies, whatever stale state another style left behind.
  const stillNarration = isStillNarrationStyle(visualStyle)
  const audioOptions = effectiveAudioOptions(visualStyle, { narration: narrationEnabled, lipSynced: lipSyncEnabled, voiceStyle })
  const effectiveNarration = audioOptions.narration
  const effectiveLipSync = audioOptions.lip_synced
  const effectiveVoice = audioOptions.voice_style
  const [executionMode, setExecutionMode] = useState<ExecutionMode>('auto')
  const [comparisonMode, setComparisonMode] = useState<ExecutionMode>('parallel')
  const [comparisonRunning, setComparisonRunning] = useState(false)
  const [comparisonStarted, setComparisonStarted] = useState(false)
  const [phase, setPhase] = useState<Phase>('brief')
  const [generationStatus, setGenerationStatus] = useState<GenerationStatus>('idle')
  const [plan, setPlan] = useState<StoryPlan | null>(null)
  const [generatedPrompt, setGeneratedPrompt] = useState('')
  const [editablePrompt, setEditablePrompt] = useState('')
  const [characterMapping, setCharacterMapping] = useState<CharacterMapping>({})
  const [mappingRole, setMappingRole] = useState<string | null>(null)
  const [mappingPreviews, setMappingPreviews] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const promptRequest = useRef<AbortController | null>(null)
  const [promptElapsed, setPromptElapsed] = useState<number | null>(null)
  const conversationRequestId = useRef(crypto.randomUUID().replaceAll('-', ''))
  const targetLibraryId = useRef('recent')
  const conversationLoadGeneration = useRef(0)
  const currentConversation = useRef('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [projectId, setProjectId] = useState('')
  const [projectPhase, setProjectPhase] = useState<'idle' | 'running' | 'review' | 'checking'>('checking')
  const [activityError, setActivityError] = useState('')
  const [scenePipeline, setScenePipeline] = useState<ScenePipeline | null>(null)
  const [sceneProductionRun, setSceneProductionRun] = useState(false)
  const [assemblyNeeded, setAssemblyNeeded] = useState(false)
  const [conversationId, setConversationId] = useState('')
  const [draftSaved, setDraftSaved] = useState(false)
  const [promptAutoSaving, setPromptAutoSaving] = useState(false)
  const [promptAutoSaveFailed, setPromptAutoSaveFailed] = useState(false)
  const promptSaveQueue = useRef<Promise<void>>(Promise.resolve())
  const [jobId, setJobId] = useState('')
  const [progress, setProgress] = useState('')
  const [progressPercent, setProgressPercent] = useState(0)
  const [pipelineSteps, setPipelineSteps] = useState<VideoPipelineStep[]>([])
  // One progress contract: still/stick generations show only the
  // backend's unified applicable stages. A legacy coarse list
  // (prepare/load_model/render/review/export, e.g. from an old saved
  // job) is never shown for them -- empty unified steps win instead.
  const legacyPipeline = pipelineSteps.some(step => step.id === 'load_model')
  const unifiedPipelineSteps = stillNarration
    ? (legacyPipeline ? [] : pipelineSteps) : undefined
  const [operationLog, setOperationLog] = useState<VideoOperationEvent[]>([])
  const [currentOperation, setCurrentOperation] = useState('')
  const [resourceSnapshot, setResourceSnapshot] = useState<VideoResourceSnapshot | null>(null)
  const [processing, setProcessing] = useState<VideoProcessingState | null>(null)
  const [sceneQualification, setSceneQualification] = useState<SceneQualification | null>(null)
  const [machineProfile, setMachineProfile] = useState<MachineProfile | null>(null)
  const [qualifying, setQualifying] = useState(false)
  const [qualificationMessage, setQualificationMessage] = useState('')
  const [qualificationProgress, setQualificationProgress] = useState<QualificationProgress | null>(null)
  const qualificationRequest = useRef<string | null>(null)
  const qualificationCancelling = useRef(false)
  const [reviewSummary, setReviewSummary] = useState<VideoReviewSummary | null>(null)
  const [runMetrics, setRunMetrics] = useState<VideoRunMetrics | null>(null)
  const [preparationStarted, setPreparationStarted] = useState<number | null>(null)
  const [frameProgress, setFrameProgress] = useState<VideoFrameProgress | undefined>()
  const [elapsedSeconds, setElapsedSeconds] = useState<number | undefined>()
  const [actualDurationSeconds, setActualDurationSeconds] = useState<number | null>(null)
  const [estimatedRemainingSeconds, setEstimatedRemainingSeconds] = useState<number | null>(null)
  const [videoPath, setVideoPath] = useState('')
  const [projectStatus, setProjectStatus] = useState('draft')
  const [videoUrl, setVideoUrl] = useState('')
  const [sectionMount, setSectionMount] = useState<HTMLDivElement | null>(null)
  const [savedExports, setSavedExports] = useState<Array<{ created_by?: string; path?: string; quality_review?: { unapproved_timestamps?: Array<{ start_seconds: number; end_seconds: number }>; adjusted_timestamps?: Array<{ start_seconds: number; end_seconds: number }>; audio_review?: { soundscape?: { status: string; sounds?: string[]; reason?: string } } } }>>([])
  const [supportedVideoLanguages, setSupportedVideoLanguages] = useState<string[]>([])
  const [selectedVideoLanguages, setSelectedVideoLanguages] = useState<string[]>([])
  const [defaultVideoLanguage, setDefaultVideoLanguage] = useState('')
  const [languageToAdd, setLanguageToAdd] = useState('')
  const [videoLanguagesLoading, setVideoLanguagesLoading] = useState(true)

  useEffect(() => () => promptRequest.current?.abort(), [])
  useEffect(() => {
    if (promptElapsed === null) return
    const started = Date.now() - promptElapsed * 1000
    const timer = window.setInterval(() => setPromptElapsed(Math.floor((Date.now() - started) / 1000)), 1000)
    return () => window.clearInterval(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [promptElapsed === null])

  useEffect(() => {
    let live = true
    if (!projectId) { setProjectPhase('idle'); setActivityError(''); setScenePipeline(null); return () => { live = false } }
    setProjectPhase('checking')
    const poll = async () => {
      try {
        const result = await readResponse(await fetch('/api/video/projects/activity', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ project_id: projectId }),
        }))
        if (live) {
          setProjectPhase(result.active ? 'running' : result.phase === 'review' ? 'review' : 'idle')
          setScenePipeline(result.scene_pipeline || null)
          setActivityError('')
        }
      } catch (reason) {
        if (live) {
          setProjectPhase('checking')
          setActivityError(reason instanceof Error ? reason.message : 'Could not check generation status.')
        }
      }
    }
    void poll()
    const timer = window.setInterval(() => void poll(), 2000)
    return () => { live = false; window.clearInterval(timer) }
  }, [projectId])

  const generationLocked = busy || projectPhase === 'running' || projectPhase === 'checking' || generationStatus === 'running'

  useEffect(() => {
    let active = true
    void fetch('/api/video/projects', { cache: 'no-store' }).then(response => response.json()).then(result => {
      if (!active || !Array.isArray(result.projects)) return
      for (const project of result.projects) {
        if (project.active_job_id && project.manifest?.conversation_id) {
          trackVideoActivity(String(project.manifest.conversation_id), String(project.active_job_id))
        }
      }
    }).catch(() => undefined)
    return () => { active = false }
  }, [])

  useEffect(() => {
    if (preparationStarted === null) return
    let active = true
    const tick = () => {
      const elapsed = Math.max(0, (Date.now() - preparationStarted) / 1000)
      setElapsedSeconds(elapsed)
      setRunMetrics({ total_seconds: elapsed, prepare_seconds: elapsed, overhead_seconds: 0,
        phases: { render_seconds: null, review_seconds: null, export_seconds: null }, final: false,
        basis: 'Local preparation time. Rendering has not started.' })
    }
    const sample = () => {
      void invoke<VideoResourceSnapshot>('video_preparation_resources')
        .then(value => { if (active) setResourceSnapshot(value) }).catch(() => undefined)
    }
    tick(); sample()
    const timer = window.setInterval(tick, 1000)
    const resources = window.setInterval(sample, 5000)
    return () => { active = false; window.clearInterval(timer); window.clearInterval(resources) }
  }, [preparationStarted])
  const reloadExports = async () => {
    if (!projectId) return
    try {
      const result = await readResponse(await fetch('/api/video/projects', { cache: 'no-store' }))
      const project = Array.isArray(result.projects) ? result.projects.find((item: any) => item.id === projectId) : null
      const exports = Array.isArray(project?.manifest?.exports) ? project.manifest.exports : []
      setSavedExports(exports)
      const path = String(exports.at(-1)?.path || '')
      if (path) { setVideoPath(path); setVideoUrl(await findGeneratedVideoUrl(path)) }
    } catch { /* The saved project can be reopened to retry. */ }
  }
  useEffect(() => {
    setSavedExports([])
    if (generationStatus === 'complete' && projectId) void reloadExports()
  }, [projectId, generationStatus])
  useEffect(() => {
    let live = true
    setSceneQualification(null)
    setMachineProfile(null)
    if (!qualificationRequest.current) setQualificationMessage('')
    if (projectId && draftSaved) {
      void invoke<QualificationStatus>('scene_qualification_status', { projectId })
        .then(result => {
          if (live) { setSceneQualification(result.qualification); setMachineProfile(result.machine_profile) }
        }).catch(() => undefined)
    }
    return () => { live = false }
  }, [projectId, draftSaved])
  useEffect(() => {
    setQualifying(false)
    setQualificationProgress(null)
    qualificationCancelling.current = false
    return () => {
      const requestId = qualificationRequest.current
      qualificationRequest.current = null
      if (requestId) void invoke('cancel_worker_request', { requestId }).catch(() => undefined)
    }
  }, [projectId])
  useEffect(() => {
    let disposed = false
    let unlisten: (() => void) | undefined
    void listen<QualificationProgress>('worker-progress', ({ payload }) => {
      if (payload.stage === 'scene_qualification' && payload.request_id === qualificationRequest.current) {
        setQualificationProgress(payload)
      }
    }).then(remove => { if (disposed) remove(); else unlisten = remove }).catch(() => undefined)
    return () => { disposed = true; unlisten?.() }
  }, [])

  const qualifyScenes = async (forceBenchmark = false) => {
    if (!projectId || !draftSaved || qualificationRequest.current) return
    const requestId = crypto.randomUUID()
    qualificationRequest.current = requestId
    qualificationCancelling.current = false
    setQualificationProgress(null)
    setSceneQualification(null)
    setQualifying(true)
    setQualificationMessage('Running isolated scene probes. This can take several minutes or longer.')
    try {
      const report = await invoke<SceneQualification>('qualify_scene_generation', { projectId, requestId, forceBenchmark })
      if (qualificationRequest.current !== requestId) return
      setSceneQualification(report)
      setQualificationMessage('Qualification finished. Comparison files were removed.')
      try {
        const result = await invoke<QualificationStatus>('scene_qualification_status', { projectId })
        if (qualificationRequest.current === requestId) setMachineProfile(result.machine_profile)
      } catch { /* The completed qualification remains available. */ }
    } catch (reason) {
      if (qualificationRequest.current === requestId) setQualificationMessage(qualificationCancelling.current
        ? 'Qualification cancelled. Temporary files were cleaned up.'
        : typeof reason === 'string' ? reason : 'Scene qualification could not complete.')
    } finally {
      if (qualificationRequest.current === requestId) {
        qualificationRequest.current = null
        setQualifying(false)
      }
    }
  }

  const cancelQualification = () => {
    const requestId = qualificationRequest.current
    if (!requestId) return
    qualificationCancelling.current = true
    setQualificationMessage('Stopping qualification and cleaning up temporary files…')
    void invoke('cancel_worker_request', { requestId }).catch(() => undefined)
  }

  const publishProjectHeader = (name: string) => {
    const label = name.trim() || 'New Video'
    dispatchBridgeEvent(mount.ownerDocument.getElementById('workspaceTitle') || mount, 'tara:workspace-title', { text: 'Video Studio - ' + label })
  }

  const projectTitle = (name = title) => {
    if (name.trim()) return name.trim().slice(0, 120)
    const firstLine = (inputMode === 'video_prompt' ? directPrompt : brief).trim().split(/[.!?\n]/)[0].trim()
      .replace(/^(?:create|make|generate)\s+(?:a\s+)?(?:video|film|clip)\s+(?:about|of|showing)\s+/i, '')
      .replace(/[.!?]+$/, '')
    return firstLine.slice(0, 120) || (referenceVideoIds.length ? 'Next episode' : 'Video Project')
  }

  const findGeneratedVideoUrl = async (path: string) => {
    const filename = path.split(/[\\/]/).pop() || ''
    if (!filename) return ''
    try {
      const media = await readResponse(await fetch('/api/media?kind=video', { cache: 'no-store' }))
      const match = (Array.isArray(media.generated) ? media.generated : []).find((item: Record<string, unknown>) => item.filename === filename)
      return typeof match?.url === 'string' ? match.url : ''
    } catch { return '' }
  }

  const activateSavedConversation = async (id: string) => {
    const data = await new Promise<Record<string, any>>((resolve, reject) => dispatchBridgeEvent(mount.ownerDocument, 'tara:conversation-list-load-request', { resolve, reject: (reason: Error) => reject(reason) }))
    const conversation = (Array.isArray(data.conversations) ? data.conversations : []).find((item: Record<string, unknown>) => item.id === id)
    if (conversation) dispatchBridgeEvent(mount.ownerDocument, 'tara:conversation-row-open', { id, conversation, preserveVideoForm: true })
  }

  const resetToNewProject = (libraryId = 'recent') => {
    setInputMode('topic')
    currentConversation.current = ''
    setComparisonStarted(false)
    setExecutionMode('auto')
    conversationLoadGeneration.current += 1
    promptRequest.current?.abort()
    promptRequest.current = null
    targetLibraryId.current = libraryId
    conversationRequestId.current = crypto.randomUUID().replaceAll('-', '')
    setBusy(false)
    setVisualStyle('cinematic_stylized_3d')
    setVideoFormat('storytelling')
    setVoiceStyle('auto')
    setSelectedIds([])
    setTitle('')
    setBrief('')
    setDirectPrompt('')
    setReferenceVideoIds([])
    setReferenceImageIds([])
    setReferenceCharacters({})
    setDuration('15')
    setAspect('16:9')
    setFps('24')
    setResolution('576p')
    setLipSyncEnabled(true)
    setNarrationEnabled(false)
    setAmbientSoundEnabled(true)
    setNarrationVolume(1)
    setAmbienceVolume(1)
    setZoomDirection('alternate')
    setPhase('brief')
    setGenerationStatus('idle')
    setPlan(null)
    setGeneratedPrompt('')
    setEditablePrompt('')
    setProjectId('')
    setProjectStatus('draft')
    setConversationId('')
    setDraftSaved(false)
    setJobId('')
    setVideoPath('')
    setVideoUrl('')
    setProgress('')
    setProgressPercent(0)
    setPipelineSteps([])
    setOperationLog([])
    setCurrentOperation('')
    setResourceSnapshot(null)
    setProcessing(null)
    setReviewSummary(null)
    setRunMetrics(null)
    setFrameProgress(undefined)
    setElapsedSeconds(undefined)
    setEstimatedRemainingSeconds(null)
    setError('')
    setNotice('')
    publishProjectHeader('')
  }

  const loadConversationProject = async (id: string, conversationTitle = '') => {
    setInputMode('topic')
    setDirectPrompt('')
    currentConversation.current = id
    setComparisonStarted(false)
    const generation = ++conversationLoadGeneration.current
    promptRequest.current?.abort()
    promptRequest.current = null
    setBusy(false)
    setConversationId(id)
    setProjectId('')
    setProjectStatus('draft')
    setDraftSaved(false)
    setTitle(conversationTitle)
    setBrief('')
    setReferenceVideoIds([])
    setReferenceImageIds([])
    setReferenceCharacters({})
    setVisualStyle('cinematic_stylized_3d')
    setVideoFormat('storytelling')
    setVoiceStyle('auto')
    setExecutionMode('auto')
    setSelectedIds([])
    setDuration('15')
    setAspect('16:9')
    setFps('24')
    setResolution('576p')
    setLipSyncEnabled(true)
    setNarrationEnabled(false)
    setAmbientSoundEnabled(true)
    setPlan(null)
    setGenerationStatus('idle')
    setGeneratedPrompt('')
    setEditablePrompt('')
    setJobId('')
    setVideoPath('')
    setVideoUrl('')
    setProgress('')
    setProgressPercent(0)
    setPipelineSteps([])
    setOperationLog([])
    setCurrentOperation('')
    setResourceSnapshot(null)
    setReviewSummary(null)
    setRunMetrics(null)
    setFrameProgress(undefined)
    setElapsedSeconds(undefined)
    setEstimatedRemainingSeconds(null)
    setError('')
    setNotice('')
    setPhase('brief')
    try {
      const result = await readResponse(await fetch('/api/video/projects', { cache: 'no-store' }))
      if (generation !== conversationLoadGeneration.current) return
      const projects = Array.isArray(result.projects) ? result.projects as Array<Record<string, any>> : []
      const project = projects.find(item => item.manifest?.conversation_id === id)
      if (!project) return
      const manifest = project.manifest && typeof project.manifest === 'object' ? project.manifest : {}
      const savedCulinary = String(manifest.visual_style || '').startsWith('culinary_')
      setInputMode(manifest.input_mode === 'video_prompt' ? 'video_prompt' : 'topic')
      const storyPlan = (manifest.character_mapping_source_plan || manifest.story_plan) as StoryPlan | null
      const projectTitle = String(conversationTitle || project.title || '')
      const sourceBrief = manifest.input_mode === 'video_prompt' ? '' : String(manifest.source_brief || (storyPlan ? '' : project.prompt || ''))
      setTitle(projectTitle)
      publishProjectHeader(projectTitle)
      setBrief(savedCulinary ? String(project.prompt || sourceBrief) : sourceBrief)
      setDirectPrompt(manifest.input_mode === 'video_prompt' ? String(project.prompt || '') : '')
      setReferenceVideoIds(Array.isArray(manifest.brief_reference_video_ids)
        ? manifest.brief_reference_video_ids.filter((id: unknown): id is string => typeof id === 'string').slice(0, 5)
        : manifest.episode_source_id ? [String(manifest.episode_source_id)] : [])
      setReferenceImageIds(Array.isArray(manifest.brief_reference_image_ids)
        ? manifest.brief_reference_image_ids.filter((id: unknown): id is string => typeof id === 'string').slice(0, 8) : [])
      setReferenceCharacters(manifest.reference_characters && typeof manifest.reference_characters === 'object'
        ? manifest.reference_characters : {})
      setVisualStyle(readVisualStyle(manifest.visual_style))
      setVideoFormat(readVideoFormat(manifest.video_format, savedCulinary))
      setVoiceStyle(readVoiceStyle(manifest.voice_style))
      setVoicePreset(readVoicePreset(manifest.voice_preset))
      setStickCastMode(readStickCastMode(manifest.stick_cast_mode))
      setStickPalette(readStickPalette(manifest.stick_palette))
      setStickRenderMode(readStickRenderMode(manifest.stick_render_mode))
      setStickCaptions(Boolean(manifest.stick_captions))
      setStickCaptionFormat(readStickCaptionFormat(manifest.stick_caption_format))
      setStickHud(manifest.stick_hud !== false)
      setStickMusic(manifest.stick_music !== false)
      const briefIds = manifest.brief_character_ids || manifest.character_ids
      setSelectedIds(isStickFigureStyle(readVisualStyle(manifest.visual_style)) ? []
        : Array.isArray(briefIds) ? briefIds.filter((value: unknown): value is string => typeof value === 'string') : [])
      setDuration(String(project.target_duration || 15))
      setAspect(String(project.aspect_ratio || '16:9'))
      setFps(String(project.frame_rate || 24))
      setResolution(String(manifest.resolution || '576p'))
      const restoredStyle = readVisualStyle(manifest.visual_style)
      const restoredAudio = effectiveAudioOptions(restoredStyle, {
        narration: Boolean(manifest.narration_requested),
        lipSynced: Boolean(manifest.lip_synced_requested),
        voiceStyle: readVoiceStyle(manifest.voice_style),
      })
      setLipSyncEnabled(restoredAudio.lip_synced)
      setNarrationEnabled(restoredAudio.narration)
      setVoiceStyle(restoredAudio.voice_style)
      setZoomDirection(readZoomDirection(manifest.zoom_direction))
      setImageMode(manifest.image_mode === 'hybrid' || (manifest.image_mode === 'z' && !(Array.isArray(briefIds) && briefIds.length)) ? manifest.image_mode : manifest.image_mode === 'z' ? 'hybrid' : 'klein')
      setAmbientSoundEnabled(Boolean(manifest.ambience_requested))
      setNarrationVolume(readVolume(manifest.narration_volume))
      setAmbienceVolume(readVolume(manifest.ambience_volume))
      setExecutionMode('auto')
      const originalPrompt = String(manifest.story_plan_prompt_original || (storyPlan ? project.prompt || '' : ''))
      setPlan(storyPlan)
      const savedProfiles: Character[] = Array.isArray(manifest.character_profiles) ? manifest.character_profiles : []
      setCharacterMapping(isStickFigureStyle(readVisualStyle(manifest.visual_style)) ? {}
        : manifest.character_mapping && typeof manifest.character_mapping === 'object'
        ? manifest.character_mapping : storyPlan ? autoMapCast(storyPlan, savedProfiles) : {})
      setMappingRole(null)
      setMappingPreviews(manifest.character_mapping_previews || {})
      setGeneratedPrompt(originalPrompt)
      setEditablePrompt(String(manifest.character_mapping_source_plan ? manifest.character_mapping_source_prompt : project.prompt || ''))
      setProjectId(String(project.id || ''))
      setProjectStatus(String(project.status || 'draft'))
      setDraftSaved((project.status === 'draft' || project.status === 'generated') && (!storyPlan || Boolean(manifest.character_mapping)))
      setSelectedVideoLanguages(Array.isArray(manifest.video_languages) ? manifest.video_languages.map((item: unknown) => typeof item === 'string' ? item : item && typeof item === 'object' ? String((item as { code?: unknown }).code || '') : '').filter(Boolean) : [])
      const activeJobId = String(project.active_job_id || '')
      const savedGeneration = manifest.generation_state && typeof manifest.generation_state === 'object' ? manifest.generation_state as Record<string, any> : null
      setActualDurationSeconds(typeof savedGeneration?.generation_duration_seconds === 'number' ? savedGeneration.generation_duration_seconds : null)
      const exports = Array.isArray(manifest.exports) ? manifest.exports : []
      const latestExport = exports.at(-1)
      if (!activeJobId && latestExport?.execution_mode === 'parallel' && typeof latestExport.run_id === 'string') {
        void fetch(`/api/video/jobs/${encodeURIComponent(latestExport.run_id)}`, { cache: 'no-store' })
          .then(response => readResponse(response)).then(job => {
            if (generation !== conversationLoadGeneration.current) return
            setRunMetrics(job.run_metrics || null)
            setReviewSummary(job.review_summary || null)
            setElapsedSeconds(typeof job.elapsed_seconds === 'number' ? job.elapsed_seconds : undefined)
          }).catch(() => undefined)
      }
      setJobId(activeJobId)
      setProgress(String(savedGeneration?.progress || ''))
      setProgressPercent(Number(savedGeneration?.progress_percent || 0))
      setPipelineSteps(Array.isArray(savedGeneration?.pipeline_steps) ? savedGeneration.pipeline_steps : [])
      setOperationLog(Array.isArray(savedGeneration?.operation_log) ? savedGeneration.operation_log : [])
      setSceneProductionRun(savedGeneration?.scene_production === true)
      setAssemblyNeeded(savedGeneration?.needs_assembly === true)
      setCurrentOperation(String(savedGeneration?.current_operation || savedGeneration?.progress || ''))
      setResourceSnapshot(savedGeneration?.resource_snapshot && typeof savedGeneration.resource_snapshot === 'object' ? savedGeneration.resource_snapshot : null)
      setProcessing(readProcessing(savedGeneration))
      setFrameProgress(savedGeneration?.frame_progress && typeof savedGeneration.frame_progress === 'object' ? savedGeneration.frame_progress : undefined)
      setElapsedSeconds(typeof savedGeneration?.elapsed_seconds === 'number' ? savedGeneration.elapsed_seconds : undefined)
      setEstimatedRemainingSeconds(typeof savedGeneration?.estimated_remaining_seconds === 'number' ? savedGeneration.estimated_remaining_seconds : null)
      setVideoPath(String(latestExport?.path || ''))
      setVideoUrl(await findGeneratedVideoUrl(String(latestExport?.path || '')))
      if (activeJobId) {
        setProgress('Reopening the active video generation…')
        setProgressPercent(2)
        setGenerationStatus('running')
        setPhase('complete')
      } else if (project.status === 'generated') {
        setGenerationStatus('complete')
        setPhase('complete')
      } else if (['cancelled', 'failed', 'interrupted'].includes(String(savedGeneration?.status || ''))) {
        setGenerationStatus(String(savedGeneration?.status) as GenerationStatus)
        setPhase('complete')
      } else if (storyPlan) {
        setGenerationStatus('idle')
        setPhase('review')
      }
    } catch (reason) {
      if (generation === conversationLoadGeneration.current) setError(reason instanceof Error ? reason.message : 'The saved video conversation could not be opened.')
    }
  }

  const selectedCharacters = useMemo(() => characters.filter(character => selectedIds.includes(character.id)), [characters, selectedIds])
  const reviewedPlan = useMemo(() => plan ? mappedStory(plan, characterMapping, characters) : null, [plan, characterMapping, characters])
  const reviewedPrompt = useMemo(() => plan ? mappedCastPrompt(editablePrompt, plan, characterMapping, characters) : editablePrompt, [editablePrompt, plan, characterMapping, characters])
  const unmappedRoles = isStickFigureStyle(visualStyle) ? [] : plan?.characters.filter(role => !characters.some(character => character.id === characterMapping[role.name])) || []
  const changeMapping = (role: string, id: string | null) => {
    setCharacterMapping(current => ({ ...current, [role]: id }))
    setMappingRole(null)
    setDraftSaved(false)
  }
  const editReviewedPrompt = (text: string) => {
    if (!plan) { setEditablePrompt(text); return }
    const reverse = castReplacements(plan, characterMapping, characters, true).map(([a, b]) => [b, a] as [string, string])
    const originalMain = replaceCastText(text.split(castLocksMarker)[0].trimEnd(), reverse)
    const originalLocks = editablePrompt.includes(castLocksMarker) ? '\n\n' + castLocksMarker + editablePrompt.split(castLocksMarker).slice(1).join(castLocksMarker) : ''
    setEditablePrompt(originalMain + originalLocks)
    setDraftSaved(false)
  }
  const formatDuration = (value: number) => `${value.toFixed(2).replace(/\.00$/, '')}s`

  useEffect(() => {
    let active = true
    const loadCharacters = async () => {
      setCharactersLoading(true)
      setCharactersError('')
      try {
        const result = await readResponse(await fetch('/api/video/characters', { cache: 'no-store' }))
        if (active) {
          const nextCharacters = Array.isArray(result.characters) ? result.characters as Character[] : []
          setCharacters(nextCharacters)
          setSelectedIds(current => current.filter(id => nextCharacters.some(character => character.id === id)))
        }
      } catch (reason) {
        if (active) setCharactersError(reason instanceof Error ? reason.message : 'Saved characters could not be loaded.')
      } finally { if (active) setCharactersLoading(false) }
    }
    const refresh = () => void loadCharacters()
    const onOpen = (event: Event) => {
      const detail = (event as CustomEvent<{ view?: string; storyboard?: boolean; storyboardId?: string; conversationId?: string; conversationTitle?: string; newProject?: boolean; libraryId?: string; referenceImageId?: string }>).detail
      if (detail?.view === 'new-video') {
        setStoryboard(Boolean(detail.storyboard))
        setStoryboardId(detail.storyboardId || '')
        void loadCharacters()
        if (detail.newProject) {
          resetToNewProject(detail.libraryId || 'recent')
          if (detail.referenceImageId) setReferenceImageIds([detail.referenceImageId])
        }
        else if (!detail.storyboard && detail.conversationId && detail.conversationId !== currentConversation.current) {
          const id = detail.conversationId
          void fetch('/api/storyboard', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'summaries' }) })
            .then(r => r.json()).then(data => {
              if (data.projects?.some((p: { id: string }) => p.id === id)) { setStoryboardId(id); setStoryboard(true) }
              else void loadConversationProject(id, detail.conversationTitle || '')
            }).catch(() => void loadConversationProject(id, detail.conversationTitle || ''))
        }
      }
    }
    mount.ownerDocument.addEventListener('tara:open-video-studio', onOpen)
    mount.ownerDocument.addEventListener('tara:video-character-list-refresh-request', refresh)
    return () => {
      active = false
      mount.ownerDocument.removeEventListener('tara:open-video-studio', onOpen)
      mount.ownerDocument.removeEventListener('tara:video-character-list-refresh-request', refresh)
    }
  }, [mount])

  useEffect(() => {
    let active = true
    const loadVideoLanguages = async () => {
      try {
        const result = await readResponse(await fetch('/api/video/languages', { cache: 'no-store' }))
        if (active) {
          const languages = Array.isArray(result.supported_languages) ? result.supported_languages as string[] : []
          setSupportedVideoLanguages(languages)
          const defaultLanguage = typeof result.default_language === 'string' ? result.default_language : ''
          setDefaultVideoLanguage(defaultLanguage)
          setSelectedVideoLanguages(current => {
            const valid = current.filter(code => languages.includes(code))
            return valid.length ? valid : defaultLanguage && languages.includes(defaultLanguage) ? [defaultLanguage] : []
          })
        }
      } catch { if (active) setSupportedVideoLanguages([]) }
      finally { if (active) setVideoLanguagesLoading(false) }
    }
    const onLanguagesChanged = (event: Event) => {
      const codes = (event as CustomEvent<{ supported_languages?: unknown }>).detail?.supported_languages
      if (!Array.isArray(codes)) return
      const languages = codes.filter((code): code is string => typeof code === 'string')
      setSupportedVideoLanguages(languages)
      const defaultLanguage = (event as CustomEvent<{ default_language?: unknown }>).detail?.default_language
      const nextDefault = typeof defaultLanguage === 'string' ? defaultLanguage : ''
      setDefaultVideoLanguage(nextDefault)
      setSelectedVideoLanguages(current => {
        const valid = current.filter(code => languages.includes(code))
        return valid.length ? valid : nextDefault && languages.includes(nextDefault) ? [nextDefault] : []
      })
    }
    void loadVideoLanguages()
    mount.ownerDocument.addEventListener('tara:video-languages-changed', onLanguagesChanged)
    return () => {
      active = false
      mount.ownerDocument.removeEventListener('tara:video-languages-changed', onLanguagesChanged)
    }
  }, [mount])

  useEffect(() => {
    if (!jobId) return
    let active = true
    let timer = 0
    const poll = async () => {
      try {
        const job = await readResponse(await fetch(`/api/video/jobs/${encodeURIComponent(jobId)}`, { cache: 'no-store' }))
        if (!active) return
        setProgress(job.progress || (job.status === 'complete' ? 'Your video is ready.' : 'Generating your video locally…'))
        setProgressPercent(Number(job.progress_percent || (job.status === 'complete' ? 100 : 0)))
        setPipelineSteps(Array.isArray(job.pipeline_steps) ? job.pipeline_steps : [])
        setOperationLog(Array.isArray(job.operation_log) ? job.operation_log : [])
        if (job.scene_production === true) setSceneProductionRun(true)
        if (typeof job.needs_assembly === 'boolean') setAssemblyNeeded(job.needs_assembly)
        setCurrentOperation(String(job.current_operation || job.progress || ''))
        setReviewSummary(job.review_summary && typeof job.review_summary === 'object' ? job.review_summary as VideoReviewSummary : null)
        setRunMetrics(job.run_metrics && typeof job.run_metrics === 'object' ? job.run_metrics as VideoRunMetrics : null)
        setResourceSnapshot(job.resource_snapshot && typeof job.resource_snapshot === 'object' ? job.resource_snapshot as VideoResourceSnapshot : null)
        setProcessing(readProcessing(job))
        setFrameProgress(job.frame_progress && typeof job.frame_progress === 'object' ? job.frame_progress as VideoFrameProgress : undefined)
        setElapsedSeconds(typeof job.elapsed_seconds === 'number' ? job.elapsed_seconds : undefined)
        setActualDurationSeconds(job.status === 'complete' && typeof job.generation_duration_seconds === 'number' ? job.generation_duration_seconds : null)
        setEstimatedRemainingSeconds(typeof job.estimated_remaining_seconds === 'number' ? job.estimated_remaining_seconds : null)
        if (job.status === 'complete') {
          setProjectStatus('generated')
          setVideoPath(job.output_path || '')
          void findGeneratedVideoUrl(job.output_path || '').then(setVideoUrl)
          setPhase('complete')
          setGenerationStatus('complete')
          setJobId('')
          setNotice('Video generated and added to your saved projects.')
          dispatchBridgeEvent(mount.ownerDocument, 'tara:video-project-list-load-request', {})
          return
        }
        if (job.status === 'failed' || job.status === 'cancelled') {
          setDraftSaved(true)
          setJobId('')
          setPhase('complete')
          setGenerationStatus(job.status)
          setProgress(job.progress || (job.status === 'failed' ? 'Video generation failed. Your saved prompt is ready to retry.' : 'Generation was cancelled. Your saved prompt is ready to retry.'))
          return
        }
      } catch (reason) {
        if (!active) return
        setProgress(reason instanceof Error ? `${reason.message} Retrying status check…` : 'Retrying status check…')
      }
      if (active) timer = window.setTimeout(() => void poll(), 750)
    }
    void poll()
    return () => { active = false; window.clearTimeout(timer) }
  }, [jobId])

  const resetGenerated = () => {
    if (promptRequest.current) {
      promptRequest.current.abort()
      promptRequest.current = null
      setBusy(false)
    }
    setPlan(null)
    setCharacterMapping({})
    setMappingRole(null)
    setMappingPreviews({})
    setGenerationStatus('idle')
    setGeneratedPrompt('')
    setEditablePrompt('')
    setDraftSaved(false)
    setJobId('')
    setVideoPath('')
    setVideoUrl('')
    setProgress('')
    setProgressPercent(0)
    setPipelineSteps([])
    setOperationLog([])
    setCurrentOperation('')
    setResourceSnapshot(null)
    setReviewSummary(null)
    setRunMetrics(null)
    setError('')
    setNotice('')
    setPhase('brief')
  }

  const applyStillNarrationDefaults = (next: VisualStyle) => {
    if (!isStillNarrationStyle(next)) return
    setNarrationEnabled(true)
    setLipSyncEnabled(false)
    setVoiceStyle(current => effectiveVoiceStyle(next, current))
  }
  const clearGalleryForStick = (next: VisualStyle) => {
    // No gallery stick: switching to stick figure clears the saved
    // character selection and mapping, so no gallery identity (or a
    // stale gender-mismatched pick) can leak into the stick cast.
    if (!isStickFigureStyle(next)) return
    setSelectedIds([])
    setCharacterMapping({})
    setReferenceCharacters({})
  }
  const chooseStyle = (next: VisualStyle) => {
    if (next === visualStyle) return
    setVisualStyle(next)
    clearGalleryForStick(next)
    applyStillNarrationDefaults(next)
    resetGenerated()
  }
  const canGenerateStyle = supportedStyle(visualStyle)
  const availableStyles = formatStyles[videoFormat]
  const selectedStyle = visualStyles.find(style => style.id === visualStyle)!

  const chooseFormat = (next: VideoFormat) => {
    if (next === videoFormat) return
    setVideoFormat(next)
    if (!formatStyles[next].includes(visualStyle)) {
      const nextStyle = formatStyles[next].find(supportedStyle) || formatStyles[next][0]
      setVisualStyle(nextStyle)
      clearGalleryForStick(nextStyle)
      applyStillNarrationDefaults(nextStyle)
    }
    setVoiceStyle('auto')
    resetGenerated()
  }

  const toggleCharacter = (character: Character) => {
    const selecting = !selectedIds.includes(character.id)
    const next = selecting ? [...selectedIds, character.id] : selectedIds.filter(id => id !== character.id)
    if (next.length > 2) { setError('Choose up to 2 saved characters.'); return }
    setError('')
    setSelectedIds(next)
    if (next.length && imageMode === 'z') { setImageMode('hybrid'); setNotice('Image model changed to Hybrid: Z-Image only cannot condition a saved character identity.') }
    if (inputMode === 'topic' && selecting && next.length === 1 && character.video_specs) {
      const nextAspect = requestedFormat.aspect || character.video_specs.aspect_ratio || '16:9'
      setAspect(nextAspect)
      if (nextAspect === '9:16' && !requestedFormat.duration) setDuration(current => String(Math.min(60, Number(current))))
      setFps(String(character.video_specs.frame_rate || '24'))
      setResolution(character.video_specs.resolution || '320p')
    }
    resetGenerated()
  }

  const buildRequest = () => ({
    prompt: effectiveBrief, category, video_format: videoFormat, visual_style: requestStyle, voice_style: effectiveVoice, zoom_direction: zoomDirection, image_mode: imageMode, stick_cast_mode: stickCastMode, stick_palette: stickPalette, stick_render_mode: stickRenderMode, stick_captions: stickCaptions, stick_caption_format: stickCaptionFormat, stick_hud: stickHud, stick_music: stickMusic, voice_preset: voicePreset, target_duration: Number(outputDuration), auto_duration: true, fit_length_to_script: !requestedFormat.duration, aspect_ratio: outputAspect,
    episode_source_id: episodeSourceId,
    brief_reference_video_ids: referenceVideoIds,
    brief_reference_image_ids: referenceImageIds,
    reference_characters: Object.fromEntries(Object.entries(referenceCharacters).filter(([image, character]) => referenceImageIds.includes(image) && selectedIds.includes(character))),
    frame_rate: Number(fps), resolution,
    narration: effectiveNarration, ambience: ambientSoundEnabled, subtitles: false,
    narration_volume: narrationVolume, ambience_volume: ambienceVolume,
    lip_synced: effectiveLipSync, character_ids: isStickFigureStyle(visualStyle) ? [] : selectedIds,
    video_languages: selectedVideoLanguages.map(code => ({ code, name: videoLanguageLabel(code) })),
  })

  const generatePrompt = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (generationLocked || episodeUploading) return
    if (formatError) { setError(formatError); return }
    if (!effectiveBrief) { setError('Describe the project or select a reference video.'); return }
    const controller = new AbortController()
    promptRequest.current = controller
    setPromptElapsed(0)
    setBusy(true); setError(''); setNotice(''); setPhase('brief')
    let endActivity = () => {}
    try {
      const linkedConversationId = await ensureVideoConversation()
      endActivity = beginStudioActivity(linkedConversationId)
      if (controller.signal.aborted) return
      if (projectId) {
        await promptSaveQueue.current
        await readResponse(await fetch('/api/video/projects/reset-generation', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ project_id: projectId, clear_prompt: true }),
        }))
        setPlan(null); setGeneratedPrompt(''); setEditablePrompt(''); setCharacterMapping({})
        setSavedExports([]); setVideoPath(''); setVideoUrl(''); setJobId('')
        setGenerationStatus('idle'); setProjectStatus('draft'); setDraftSaved(false)
        if (controller.signal.aborted) return
      }
      const result = await readResponse(await fetch('/api/video/story-plan', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...buildRequest(), project_id: projectId || undefined }), signal: controller.signal,
      }))
      if (controller.signal.aborted) return
      setPlan(result.story_plan)
      const initialMapping = autoMapCast(result.story_plan, selectedCharacters)
      setCharacterMapping(initialMapping)
      setMappingRole(null)
      const finalDuration = Number(result.story_plan?.duration_seconds || duration)
      setDuration(String(finalDuration))
      if (result.story_plan?.aspect_ratio) setAspect(String(result.story_plan.aspect_ratio))
      setGeneratedPrompt(result.prompt || '')
      setEditablePrompt(result.prompt || '')
      setDraftSaved(false)
      setPhase('review')
      setNotice('Prompt generated. Saving the project…')
      if (controller.signal.aborted) return
      const payload = { ...makeProjectPayload(linkedConversationId, result.story_plan, result.prompt, result.prompt, initialMapping), target_duration: finalDuration }
      const saved = await readResponse(await fetch(projectId ? '/api/video/projects/update' : '/api/video/projects', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(projectId ? { ...payload, project_id: projectId, refresh_story_plan: true, create_revision: true } : payload),
      }))
      if (controller.signal.aborted) return
      setProjectId(String(saved.project.id))
      setProjectStatus('draft')
      setDraftSaved(true)
      setPhase('review')
      setNotice('Prompt generated and saved'
        + (result.story_plan?.planner_model ? ` by ${result.story_plan.planner_model}` : '')
        + (typeof result.story_plan?.planner_seconds === 'number' ? ` in ${result.story_plan.planner_seconds}s` : '')
        + '. Review every section, then generate the video.'
        + (result.story_plan?.planner_warning ? ` Note: ${result.story_plan.planner_warning}.` : ''))
      publishProjectHeader(String(saved.project.title || projectTitle()))
      dispatchBridgeEvent(mount.ownerDocument, 'tara:video-project-list-load-request', {})
      void activateSavedConversation(linkedConversationId).catch(() => undefined)
    } catch (reason) {
      if (!controller.signal.aborted) {
        setNotice('')
        setError(reason instanceof Error ? reason.message : 'Tara could not generate or save the prompt.')
      }
    } finally {
      endActivity()
      if (promptRequest.current === controller) {
        promptRequest.current = null
        setPromptElapsed(null)
        setBusy(false)
      }
    }
  }

  const cancelPromptGeneration = () => {
    promptRequest.current?.abort()
    promptRequest.current = null
    setBusy(false)
    setNotice('Prompt generation cancelled.')
  }

  const ensureVideoConversation = async () => {
    const requestedTitle = projectTitle()
    if (currentConversation.current || conversationId) {
      publishProjectHeader(requestedTitle)
      return currentConversation.current || conversationId
    }
    let result: Record<string, any> | null = null
    let lastError: unknown
    for (const delay of [0, 350, 900]) {
      if (delay) await new Promise(resolve => window.setTimeout(resolve, delay))
      try {
        result = await readResponse(await fetch('/api/conversations', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind: 'video', title: requestedTitle, conversation_id: conversationRequestId.current, binned_ids: binnedConversationIds(mount.ownerDocument.defaultView?.localStorage) }) }))
        break
      } catch (error) { lastError = error }
    }
    if (!result) throw lastError instanceof Error ? lastError : new Error('Tara could not create the video conversation.')
    const id = String(result.conversation?.id || '')
    if (!id) throw new Error('Tara could not create the video conversation.')
    currentConversation.current = id
    setConversationId(id)
    if (targetLibraryId.current !== 'recent') {
      dispatchBridgeEvent(mount.ownerDocument, 'tara:video-conversation-library-request', { conversationId: id, libraryId: targetLibraryId.current })
    }
    dispatchBridgeEvent(mount.ownerDocument, 'tara:conversation-list-load-request', {})
    publishProjectHeader(requestedTitle)
    return id
  }

  const makeProjectPayload = (linkedConversationId = conversationId, storyPlan = plan, originalPrompt = generatedPrompt, promptText = editablePrompt, mapping = characterMapping) => {
    const derivedTitle = projectTitle()
    const mappedIds = isStickFigureStyle(visualStyle) ? [] : storyPlan ? [...new Set(storyPlan.characters.map(role => mapping[role.name]).filter((id): id is string => Boolean(id) && characters.some(character => character.id === id)))] : selectedIds
    const finalPrompt = storyPlan ? mappedCastPrompt(promptText, storyPlan, mapping, characters) : promptText
    return {
      mode: 'prompt', input_mode: directInput ? 'video_prompt' : inputMode, category, video_format: videoFormat, visual_style: requestStyle, voice_style: effectiveVoice, zoom_direction: zoomDirection, image_mode: imageMode, stick_cast_mode: stickCastMode, stick_palette: stickPalette, stick_render_mode: stickRenderMode, stick_captions: stickCaptions, stick_caption_format: stickCaptionFormat, stick_hud: stickHud, stick_music: stickMusic, voice_preset: voicePreset, title: derivedTitle,
      use_selected_settings: inputMode === 'video_prompt',
      prompt: directInput ? suppliedScript : (storyPlan ? finalPrompt.trim() : effectiveBrief),
      source_brief: directInput ? '' : effectiveBrief,
      episode_source_id: directInput ? '' : episodeSourceId,
      brief_reference_video_ids: directInput ? [] : referenceVideoIds,
      brief_reference_image_ids: directInput ? [] : referenceImageIds,
      reference_characters: directInput ? {} : Object.fromEntries(Object.entries(referenceCharacters).filter(([image, character]) => referenceImageIds.includes(image) && mappedIds.includes(character))),
      story_plan: directInput || !storyPlan ? null : mappedStory(storyPlan, mapping, characters), story_plan_prompt_original: directInput ? '' : originalPrompt,
      character_mapping: !directInput && storyPlan ? mapping : undefined,
      brief_character_ids: !directInput && storyPlan && !isStickFigureStyle(visualStyle) ? selectedIds : undefined,
      character_mapping_previews: !directInput && storyPlan ? mappingPreviews : undefined,
      character_mapping_source_plan: !directInput ? storyPlan : undefined,
      character_mapping_source_prompt: !directInput && storyPlan ? promptText : undefined,
      story_plan_text_edited: !directInput && promptText !== originalPrompt,
      conversation_id: linkedConversationId,
      target_duration: Number(outputDuration), aspect_ratio: outputAspect, frame_rate: Number(fps), resolution,
      narration: effectiveNarration, ambience: ambientSoundEnabled, subtitles: false, lip_synced: effectiveLipSync,
      narration_volume: narrationVolume, ambience_volume: ambienceVolume,
      generation_flow: 'auto',
      auto_duration: true, fit_length_to_script: true,
      character_ids: isStickFigureStyle(visualStyle) ? [] : directInput ? selectedIds : mappedIds,
      video_languages: selectedVideoLanguages.map(code => ({ code, name: videoLanguageLabel(code) })),
    }
  }

  // Save the reviewed prompt as soon as the cast is complete. Serialize writes
  // so a quick remap cannot overwrite a newer selection with an older one.
  useEffect(() => {
    if (phase !== 'review' || !plan || !projectId || draftSaved || unmappedRoles.length) {
      setPromptAutoSaving(false)
      return
    }
    let cancelled = false
    setPromptAutoSaveFailed(false)
    setPromptAutoSaving(true)
    const timer = window.setTimeout(() => {
      const payload = makeProjectPayload(conversationId)
      promptSaveQueue.current = promptSaveQueue.current.then(async () => {
        if (cancelled) return
        try {
          await readResponse(await fetch('/api/video/projects/update', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ ...payload, project_id: projectId, create_revision: true,
              refresh_story_plan: true, refresh_character_snapshots: true }),
          }))
          if (!cancelled) {
            setProjectStatus('draft')
            setDraftSaved(true)
          }
        } catch {
          if (!cancelled) setPromptAutoSaveFailed(true)
        } finally {
          if (!cancelled) setPromptAutoSaving(false)
        }
      })
    }, 350)
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [phase, plan, projectId, draftSaved, characterMapping, characters, editablePrompt, mappingPreviews, stickCastMode, stickPalette, stickRenderMode, stickCaptions, stickCaptionFormat, stickHud, stickMusic, voicePreset])

  const applyDirectSettings = (project: Record<string, any>) => {
    if (!directInput) return
    setDuration(String(project.target_duration || 15))
    setAspect(String(project.aspect_ratio || '16:9'))
    setFps(String(project.frame_rate || 24))
    setResolution(String(project.manifest?.resolution || '576p'))
    setEditablePrompt(suppliedScript)
  }

  const saveDraft = async () => {
    if (busy || !(directInput ? suppliedScript.trim() : effectiveBrief)) return
    setBusy(true); setError(''); setNotice(plan ? 'Saving your prompt as a project draft…' : 'Saving your initial prompt as a draft…')
    try {
      const linkedConversationId = await ensureVideoConversation()
      const payload = makeProjectPayload(linkedConversationId)
      const result = await readResponse(await fetch(projectId ? '/api/video/projects/update' : '/api/video/projects', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(projectId ? { ...payload, project_id: projectId, create_revision: true, refresh_story_plan: directInput || Boolean(plan), refresh_character_snapshots: true } : payload),
      }))
      setProjectId(result.project.id)
      applyDirectSettings(result.project)
      setProjectStatus('draft')
      setDraftSaved(true)
      setNotice('Draft saved: ' + result.project.title)
      publishProjectHeader(String(result.project.title || projectTitle()))
      dispatchBridgeEvent(mount.ownerDocument, 'tara:video-project-list-load-request', {})
      void activateSavedConversation(linkedConversationId).catch(() => undefined)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'The project draft could not be saved.')
    } finally { setBusy(false) }
  }

  const saveProjectName = async () => {
    publishProjectHeader(projectTitle())
    if (!conversationId) return
    try {
      const response = await fetch('/api/conversations/rename', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: conversationId, title: projectTitle(), binned_ids: binnedConversationIds(mount.ownerDocument.defaultView?.localStorage) }) })
      if (!response.ok) {
        const data = await response.json().catch(() => ({}))
        if (data.duplicate_title) {
          setError(await resolveConversationTitleConflictMessage(
            data.existing_title || projectTitle(), data.existing_conversation_id || '', data.existing_kind,
            mount.ownerDocument.defaultView?.localStorage))
          return
        }
        throw new Error(data.error || 'The project name could not be saved.')
      }
      dispatchBridgeEvent(mount.ownerDocument, 'tara:conversation-list-load-request', {})
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'The project name could not be saved.')
    }
  }

  const generateVideo = async (generationPolicy: 'resume' | 'fresh' = projectPhase === 'review' ? 'fresh' : 'resume') => {
    setSceneProductionRun(false)
    setAssemblyNeeded(false)
    setComparisonStarted(false)
    if (qualificationRequest.current) return
    if (generationLocked || (directInput ? !suppliedScript.trim() : !plan)) return
    if (!directInput && unmappedRoles.length) { setError('Map each character before generating the video.'); return }
    if (!directInput && plan && plan.characters.length > 8) { setError('Video generation supports up to 8 saved characters.'); return }
    if (culinary && formatError) { setError(formatError); return }
    setBusy(true); setError(''); setNotice('')
    setElapsedSeconds(0)
    setActualDurationSeconds(null)
    setEstimatedRemainingSeconds(null)
    setFrameProgress(undefined)
    setProgressPercent(2)
    setPipelineSteps([])
    setOperationLog([])
    setRunMetrics(null)
    setResourceSnapshot(null)
    setReviewSummary(null)
    setProcessing(null)
    setCurrentOperation('Preparing project')
    let preparingAt: number | null = null
    let endActivity = () => {}
    try {
      const linkedConversationId = await ensureVideoConversation()
      endActivity = beginStudioActivity(linkedConversationId)
      let id = projectId
      let freshDuration: number | undefined
      if (generationPolicy === 'fresh' && id) {
        setJobId(''); setGenerationStatus('idle')
        await promptSaveQueue.current
        const reset = await readResponse(await fetch('/api/video/projects/reset-generation', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ project_id: id, clear_prompt: false }),
        }))
        freshDuration = Number(reset.project.target_duration) || undefined
        if (freshDuration) setDuration(String(freshDuration))
        setSavedExports([]); setVideoPath(''); setVideoUrl(''); setProjectStatus('draft')
      }
      if (!id) {
        setProgress('Saving your prompt and character references…')
        const saved = await readResponse(await fetch('/api/video/projects', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(makeProjectPayload(linkedConversationId)),
        }))
        id = saved.project.id
        applyDirectSettings(saved.project)
        setProjectId(id)
        setProjectStatus('draft')
        setDraftSaved(true)
      } else if (!draftSaved || projectStatus === 'generated' || (directInput && generationStatus === 'idle')) {
        setProgress('Updating your saved prompt and character references…')
        const updated = await readResponse(await fetch('/api/video/projects/update', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...makeProjectPayload(linkedConversationId), ...(freshDuration ? { target_duration: freshDuration } : {}), project_id: id, create_revision: true, refresh_story_plan: directInput || Boolean(plan), refresh_character_snapshots: true }),
        }))
        applyDirectSettings(updated.project)
        setProjectStatus('draft')
        setDraftSaved(true)
      }
      setProgress('Preparing scene images for review…')
      if (directInput) setEditablePrompt(suppliedScript)
      setGenerationStatus('idle')
      setJobId('')
      setPhase('complete')
      preparingAt = Date.now()
      await readResponse(await fetch('/api/video/production', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ project_id: id, action: 'prepare' }),
      }))
      setPreparationStarted(null)
      setRunMetrics(null)
      setNotice('Review the scene images and animations before exporting.')
    } catch (reason) {
      setPreparationStarted(null)
      if (preparingAt !== null) {
        const elapsed = Math.max(0, (Date.now() - preparingAt) / 1000)
        setElapsedSeconds(elapsed)
        setRunMetrics({ total_seconds: elapsed, prepare_seconds: elapsed, overhead_seconds: 0,
          phases: { render_seconds: null, review_seconds: null, export_seconds: null }, final: true,
          basis: 'Preparation stopped before rendering began.' })
      }
      const detail = reason instanceof Error ? reason.message : typeof reason === 'string' ? reason : ''
      const message = detail === 'cancelled' ? 'The local request was cancelled before rendering started. You can retry the saved project.'
        : detail || 'Video generation could not start. Any saved draft is preserved.'
      setCurrentOperation('Could not start generation')
      setPhase('complete')
      setGenerationStatus('failed')
      setProgress(message)
      setError(message)
    } finally { endActivity(); setBusy(false) }
  }

  const exportApprovedScenes = async () => {
    if (generationLocked) return
    setSceneProductionRun(true)
    setAssemblyNeeded(true)
    setBusy(true); setError('')
    try {
      const generated = await readResponse(await fetch('/api/video/generate', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project_id: projectId, execution_mode: 'current', generation_policy: 'resume', scene_production: true }),
      }))
      setGenerationStatus('running'); setJobId(generated.job_id)
      setProgress('Assembling approved scenes…'); setProgressPercent(5)
      trackVideoActivity(conversationId, generated.job_id)
    } catch (reason) {
      setSceneProductionRun(false); setAssemblyNeeded(false)
      setError(reason instanceof Error ? reason.message : 'Could not export approved scenes.')
    } finally { setBusy(false) }
  }

  const cancelGeneration = async () => {
    if (!jobId) return
    try {
      await readResponse(await fetch(`/api/video/jobs/${encodeURIComponent(jobId)}/cancel`, { method: 'POST' }))
      setProgress('Cancellation requested…')
    } catch (reason) { setProgress(reason instanceof Error ? reason.message : 'Could not cancel generation.') }
  }

  const startFresh = () => void generateVideo('fresh')

  const prepareShortSample = () => {
    const sampleTitle = `${title || projectTitle()} · 10s comparison`.slice(0, 120)
    const sampleBrief = `Create a ten second excerpt with a clear visual action and continuous objects from this story: ${brief || title || projectTitle()}`
    const settings = { visualStyle, selectedIds: isStickFigureStyle(visualStyle) ? [] : selectedIds, aspect, fps, resolution, narrationEnabled, ambientSoundEnabled,
      narrationVolume, ambienceVolume, lipSyncEnabled, selectedVideoLanguages, zoomDirection, stickCastMode, stickPalette, stickRenderMode, stickCaptions, stickCaptionFormat, stickHud, stickMusic, voicePreset }
    resetToNewProject()
    setTitle(sampleTitle); setBrief(sampleBrief); setDuration('10')
    setVisualStyle(settings.visualStyle); setSelectedIds(settings.selectedIds); setAspect(settings.aspect)
    setFps(settings.fps); setResolution(settings.resolution); setNarrationEnabled(settings.narrationEnabled)
    setAmbientSoundEnabled(settings.ambientSoundEnabled)
    setNarrationVolume(settings.narrationVolume); setAmbienceVolume(settings.ambienceVolume)
    setLipSyncEnabled(settings.lipSyncEnabled); setSelectedVideoLanguages(settings.selectedVideoLanguages); setZoomDirection(settings.zoomDirection)
    setStickCastMode(settings.stickCastMode); setStickPalette(settings.stickPalette); setStickRenderMode(readStickRenderMode(settings.stickRenderMode)); setStickCaptions(settings.stickCaptions); setStickCaptionFormat(settings.stickCaptionFormat); setStickHud(settings.stickHud); setStickMusic(settings.stickMusic); setVoicePreset(settings.voicePreset)
    publishProjectHeader(sampleTitle)
    setNotice('Review this 10 second brief, then generate its prompt. Use the same saved sample for both flows.')
  }

  const generateComparison = async () => {
    if (!projectId || Number(duration) > 15 || generationLocked || comparisonRunning) return
    setBusy(true); setError('')
    try {
      const result = await readResponse(await fetch('/api/video/generate', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project_id: projectId, execution_mode: comparisonMode, comparison: true }),
      }))
      trackVideoActivity(currentConversation.current || conversationId, result.job_id)
      setGenerationStatus('running'); setPhase('complete'); setJobId(result.job_id)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'The comparison run could not start.')
    } finally { setBusy(false) }
  }

  const openCharacters = () => dispatchBridgeEvent(mount.ownerDocument, 'tara:open-video-studio', { view: 'library', section: 'characters' })
  const openVideoLibrary = () => dispatchBridgeEvent(mount.ownerDocument, 'tara:open-video-studio', {
    view: 'library', section: 'videos', filename: videoPath.split(/[\\/]/).pop() || '',
  })

  const genderWarning = isStickFigureStyle(visualStyle) ? null : genderMismatch(brief, selectedCharacters, characters)
  const castSection = isStickFigureStyle(visualStyle) ? (
        <section className="cat-video-card cat-video-cast-section">
          <div className="cat-video-section-head"><span className="cat-video-step-number">05</span><div><h2>Video Cast</h2><p>Stick figure stories use no gallery character — the stick cast comes from your brief.</p></div></div>
        </section>
  ) : (
        <section className="cat-video-card cat-video-cast-section">
          <div className="cat-video-section-head"><span className="cat-video-step-number">05</span><div><h2>Video Cast</h2><p>Select up to 2 saved characters.</p></div></div>
          {genderWarning && <p role="alert" className="cat-video-inline-error">Your story character looks {genderWarning.wanted}, but {genderWarning.selected.name} is {genderWarning.chosen}.{genderWarning.suggestion ? <> Use {genderWarning.suggestion.name} instead? <button type="button" className="cat-video-text-button" onClick={() => setSelectedIds([genderWarning.suggestion!.id])}>Select {genderWarning.suggestion.name}</button></> : ' Choose a matching gallery character.'}</p>}
          {charactersLoading ? <div className="cat-video-inline-state">Loading saved characters…</div> : charactersError ? <div className="cat-video-inline-error">{charactersError}<button type="button" className="cat-video-text-button" onClick={() => dispatchBridgeEvent(mount.ownerDocument, 'tara:video-character-list-refresh-request')}>Try again</button></div> : characters.length ? <div className="cat-video-character-grid">{characters.map(character => <button type="button" className="cat-video-character-card" aria-pressed={selectedIds.includes(character.id)} key={character.id} title={character.description} onClick={() => toggleCharacter(character)}><span className="cat-video-cast-frame">
            {(character.character_image_id || character.generated_media_id)
              ? <MediaThumbnail className="cat-video-cast-preview" id={character.character_image_id || character.generated_media_id!} kind={character.character_image_id ? 'image' : 'video'} alt={`${character.name} preview`} />
              : <span className="cat-video-character-avatar" aria-label="No character image">♙</span>}
            </span><span className="cat-video-character-copy"><strong>{character.name}</strong><small>{character.description}</small>{character.dialogue_style && <em>{character.dialogue_style}</em>}</span><span className="cat-video-checkmark" aria-hidden="true">{selectedIds.includes(character.id) ? '✓' : '+'}</span></button>)}</div> : <div className="cat-video-empty-cast"><span className="cat-video-cast-icon">♙</span><span><strong>No saved characters yet</strong><small>Add characters in Studio → Characters, or continue and let Tara create a consistent cast for this video.</small></span><button type="button" className="cat-video-secondary" onClick={openCharacters}>Open Characters</button></div>}
          <p className="cat-video-footnote">Selected characters: {selectedCharacters.length ? selectedCharacters.map(character => character.name).join(', ') : inputMode === 'video_prompt' ? 'No saved characters selected.' : 'Tara will create a small, consistent cast for this story.'}</p>
        </section>
  )

  if (storyboard) return <Suspense fallback={<LoadingState message="Loading storyboard…" />}><StoryboardStudio key={storyboardId} document={mount.ownerDocument} initialId={storyboardId}
    initialStyle={visualStyle === 'cinematic_cartoon_3d' ? 'cartoon' : visualStyle === 'photorealistic_3d' ? 'realistic' : visualStyle === 'comic_book' ? 'comic' : 'cinematic'}
    onBack={() => { setStoryboard(false); setStoryboardId('') }} /></Suspense>

  return <div className="category-video-page-content">
    <ParallelRecovery projectId={projectId || ''} onStarted={id => {
      trackVideoActivity(currentConversation.current || conversationId, id)
      setJobId(id); setGenerationStatus('running'); setPhase('complete')
      setProgress('Resuming the interrupted parallel run…'); setProgressPercent(2)
    }} />
    <header className="cat-video-header">
      <div><p className="cat-video-eyebrow">VIDEO STUDIO <span>/</span> STORY VIDEOS</p><h1>Build a story-driven video</h1><p>Choose a format, describe the story, review Tara’s complete visual plan, then generate the video.</p></div>
      <div className="cat-video-header-badge"><span className="cat-video-badge-icon">✦</span><span><strong>{styleLabel}</strong><small>Selected visual style</small></span></div>
    </header>

    <ol className="cat-video-stepbar" aria-label="Creation steps">
      <li><button type="button" className={phase === 'brief' ? 'active' : plan ? 'complete' : ''} aria-current={phase === 'brief' ? 'step' : undefined} onClick={() => setPhase('brief')} disabled={busy && !plan}><i>1</i> {directInput ? 'Video Prompt' : 'Brief & cast'}</button><b aria-hidden="true">—</b></li>
      {!directInput && <li><button type="button" className={phase === 'review' ? 'active' : phase === 'complete' ? 'complete' : ''} aria-current={phase === 'review' ? 'step' : undefined} onClick={() => setPhase('review')} disabled={!plan}><i>2</i> Prompt review</button><b aria-hidden="true">—</b></li>}
      <li><button type="button" className={phase === 'complete' ? 'active' : ''} aria-current={phase === 'complete' ? 'step' : undefined} onClick={() => setPhase('complete')} disabled={directInput ? !projectId : !plan}><i>{directInput ? 2 : 3}</i> Video</button></li>
    </ol>
    {activityError && <p role="alert" className="cat-video-error">Could not check generation status. Retrying automatically. {activityError}</p>}
    {phase === 'complete' && generationStatus === 'idle' && scenePipeline && <SceneProductionProgress pipeline={scenePipeline} />}

    {phase === 'brief' && <form className={`cat-video-workbench${stacked ? ' cat-video-direct-workbench' : ''}`} onSubmit={event => {
      if (!canGenerateStyle) { event.preventDefault(); setError('This style is available for selection only. Video generation is not connected yet.'); return }
      if (directInput) { event.preventDefault(); void generateVideo() }
      else void generatePrompt(event)
    }}>
        <section className="cat-video-card cat-video-category-section">
          <div className="cat-video-section-head"><span className="cat-video-step-number">01</span><div><h2>Video Format</h2></div></div>
          <div className="cat-video-format-row" role="group" aria-label="Video format">
            {videoFormats.map(([format, label]) => <button type="button" key={format} aria-pressed={videoFormat === format} aria-describedby={`format-tip-${format}`} onClick={() => chooseFormat(format)}>
              <VideoStyleIcon name={format} /><strong>{label}</strong>
              <span className="cat-video-format-tooltip" id={`format-tip-${format}`} role="tooltip">{formatTooltips[format]}</span>
            </button>)}
          </div>
          <div className="cat-video-style-picker">
            <div className="cat-video-style-options">
            <div className="cat-video-section-head cat-video-style-head"><span className="cat-video-step-number">02</span><div><h2>Visual Style</h2></div></div>
            <div className="cat-video-category-row" role="group" aria-label="Video visual style" style={{ gridTemplateColumns: `repeat(${Math.ceil(availableStyles.length / 2)}, minmax(0, 96px))` }}>
            {availableStyles.map(id => {
              const style = visualStyles.find(item => item.id === id)!
              return <div className="cat-video-category-choice" key={style.id}>
              <button type="button" className="cat-video-style-choice" aria-pressed={visualStyle === style.id} aria-label={`Select ${style.label}`} aria-describedby={`style-tip-${id}`} onClick={() => chooseStyle(style.id)}>
                <span className="cat-video-category-icon"><img src={styleThumbnails[style.id]} alt="" /></span>
                <strong>{style.label}</strong>
                <span className="cat-video-style-tooltip" id={`style-tip-${id}`} role="tooltip"><span>{style.description}</span><span>{formatTooltips[videoFormat]}</span></span>
              </button>
            </div>})}
            </div>
            </div>
            <figure className="cat-video-style-preview">
              <img src={styleThumbnails[visualStyle]} alt={`${selectedStyle.label} style preview`} />
            </figure>
          </div>
          {videoFormat === 'storyboard' && <button type="button" className="cat-video-secondary cat-video-open-storyboard" disabled={!storyboardStyle(visualStyle)} onClick={() => { setStoryboardId(''); setStoryboard(true) }}>Open storyboard studio</button>}
          {!canGenerateStyle && <p className="cat-video-privacy-note">Whiteboard and handwriting need a dedicated drawing and text renderer. Choose another style for scene generation.</p>}
        </section>

      <>
      <main className="cat-video-main-column">
        {stacked && castSection}

        <section className="cat-video-card">
          <div className="cat-video-section-head"><span className="cat-video-step-number">{videoFormat === 'storytelling' ? '03' : '04'}</span><div><h2>Project Description</h2></div></div>
          {<fieldset className="cat-video-input-mode" disabled={busy || generationStatus === 'running'}>
            <legend>Input type</legend>
            <label><input type="radio" name="video-input-mode" checked={inputMode === 'topic'} onChange={() => { setInputMode('topic'); resetGenerated() }} /> Topic or Brief</label>
            <label><input type="radio" name="video-input-mode" checked={inputMode === 'video_prompt'} onChange={() => { setInputMode('video_prompt'); resetGenerated() }} /> Video Prompt</label>
          </fieldset>}
          <label className="cat-video-field">Project name (Optional)<input value={title} maxLength={120}
            placeholder="A short name for this video" onChange={event => { setTitle(event.target.value); publishProjectHeader(projectTitle(event.target.value)); if (projectId) setDraftSaved(false) }}
            onBlur={() => void saveProjectName()} /></label>
          <div className="cat-video-field">
            <label htmlFor="cat-video-topic">{inputMode === 'video_prompt' ? 'Video Prompt' : `Topic or brief${referenceVideoIds.length ? ' (optional)' : ''}`}</label>
            <div className="cat-brief-input">
              <textarea id="cat-video-topic" required={directInput || !referenceVideoIds.length} maxLength={20000} rows={6} value={inputMode === 'video_prompt' ? directPrompt : brief} placeholder={inputMode === 'video_prompt' ? 'Paste the video prompt to generate directly…' : referenceVideoIds.length ? 'Leave blank for Tara to choose the next episode, or add guidance…' : 'What happens in the video? Describe the setting, key moments, mood, and ending…'} onChange={event => { if (inputMode === 'video_prompt') setDirectPrompt(event.target.value); else { updateBrief(event.target.value); return }; resetGenerated() }} />
              {inputMode === 'topic' && <VideoBriefReferences imageIds={referenceImageIds} videoIds={referenceVideoIds} disabled={busy}
                onBusy={setEpisodeUploading}
                onImages={ids => {
                  setReferenceImageIds(ids)
                  setReferenceCharacters(current => Object.fromEntries(Object.entries(current).filter(([id]) => ids.includes(id))))
                  resetGenerated()
                }}
                onVideos={(ids, ratio) => { setReferenceVideoIds(ids); if (ids.length === 1 && (ratio === '16:9' || ratio === '9:16')) setAspect(ratio); resetGenerated() }} />}
            </div>
            {inputMode === 'topic' && formatError && <small role="alert">{formatError}</small>}
            {inputMode === 'topic' && selectedCharacters.length > 0 && referenceImageIds.map((id, index) =>
              <label className="cat-video-field" key={id}>Reference image {index + 1} depicts
                <select value={referenceCharacters[id] || ''} onChange={event => {
                  setReferenceCharacters(current => ({ ...current, [id]: event.target.value })); resetGenerated()
                }}>
                  <option value="">General visual reference</option>
                  {selectedCharacters.map(character => <option key={character.id} value={character.id}>{character.name}</option>)}
                </select>
              </label>)}
          </div>
          {inputMode === 'topic' && episodeSourceId && <button type="button" className="cat-video-secondary" disabled={busy} onClick={() => {
            setBrief('Create the next episode of the uploaded video. Keep the same characters, outfits, visual style, setting, camera movement and pacing. Continue from the ending with a new event: [describe what happens next]. Keep the dialogue and mood consistent.'); resetGenerated()
          }}>Use example episode prompt</button>}
        </section>

        {videoFormat !== 'storytelling' && <div className="cat-video-prompt-actions" data-generating={busy && Boolean(promptRequest.current)}>
          <button className="cat-video-primary" type="submit" disabled={generationLocked || episodeUploading || (inputMode === 'topic' && Boolean(formatError)) || !(directInput ? suppliedScript.trim() : effectiveBrief)}>{busy && promptRequest.current ? <><span className="cat-video-spinner"/> Writing the plan…{promptElapsed !== null ? ` ${promptElapsed}s` : ''}{promptElapsed !== null && promptElapsed >= 55 ? ' · planner still writing; it fails clearly rather than lowering quality' : ''}</> : directInput ? 'Generate Video' : referenceVideoIds.length ? 'Plan next episode' : 'Generate prompt'}<span aria-hidden="true">→</span></button>
          {busy && promptRequest.current && <button className="cat-video-secondary" type="button" onClick={cancelPromptGeneration}>Cancel generation</button>}
          <button className="cat-video-secondary" type="button" onClick={() => void saveDraft()} disabled={busy || episodeUploading || !(directInput ? suppliedScript.trim() : effectiveBrief) || draftSaved}>{draftSaved ? 'Draft saved' : 'Save draft'}</button>
        </div>}
      </main>

      <aside className="cat-video-side-column">
        {<section className="cat-video-card cat-video-output-card">
          <div className="cat-video-section-head"><span className="cat-video-step-number">{videoFormat === 'storytelling' ? '04' : '03'}</span><div><h2>Video settings</h2></div></div>
          <div className="cat-video-output-fields">
            <span>Frame layout</span><span>Resolution</span><span>Frame rate</span>
            <select aria-label="Frame layout" value={aspect} disabled={Boolean(requestedFormat.aspect)} onChange={event => { setAspect(event.target.value); if (event.target.value === '9:16') setDuration(current => String(Math.min(60, Number(current)))); resetGenerated() }}><option value="16:9">16:9 · Landscape</option><option value="9:16">9:16 · Portrait</option></select>
            <select aria-label="Resolution" value={resolution} onChange={event => { setResolution(event.target.value); resetGenerated() }}><option value="320p">320p · Draft</option><option value="448p">448p · Standard</option><option value="576p">576p · High</option></select>
            <select aria-label="Frame rate" value={fps} onChange={event => { setFps(event.target.value); resetGenerated() }}><option value="12">12 fps</option><option value="15">15 fps</option><option value="24">24 fps · Cinematic</option><option value="25">25 fps</option><option value="30">30 fps · Smooth</option><option value="50">50 fps</option><option value="60">60 fps</option></select>
          </div>
          <small>Tara determines the duration from the brief, actions and dialogue.</small>
          <div className="cat-video-audio-options" role="group" aria-label="Audio options">
            <label><input type="checkbox" checked={effectiveLipSync} disabled={stillNarration} onChange={event => { setLipSyncEnabled(event.target.checked); resetGenerated() }} />Lip-sync</label>
            <label><input type="checkbox" checked={effectiveNarration} disabled={stillNarration} onChange={event => { setNarrationEnabled(event.target.checked); resetGenerated() }} />Narration</label>
            <label><input type="checkbox" checked={ambientSoundEnabled} onChange={event => { setAmbientSoundEnabled(event.target.checked); resetGenerated() }} />Ambient sound</label>
          </div>
          {stillNarration && <p className="cat-video-privacy-note">{isStickFigureStyle(visualStyle) ? 'Stick figures are drawn deterministically with narration — no gallery character, no lip-sync, no LTX.' : `${selectedStyle.label} stills use narration — no lip-sync needed. Each scene is a still image with a slow zoom while the narrator speaks.`}</p>}
          <div style={{ display: 'grid', gap: 6, marginTop: 8 }}>
            <label>Narration volume {Math.round(narrationVolume * 100)}%
              <input type="range" min={0} max={150} step={5} value={Math.round(narrationVolume * 100)} disabled={!effectiveNarration} aria-label="Narration volume" onChange={event => { setNarrationVolume(Number(event.target.value) / 100); setDraftSaved(false) }} />
            </label>
            <label>Ambience volume {Math.round(ambienceVolume * 100)}%
              <input type="range" min={0} max={150} step={5} value={Math.round(ambienceVolume * 100)} disabled={!ambientSoundEnabled} aria-label="Ambience volume" onChange={event => { setAmbienceVolume(Number(event.target.value) / 100); setDraftSaved(false) }} />
            </label>
            <small>100% keeps the current mix; 0% mutes that stem.</small>
          </div>
          <div className="cat-video-field cat-video-voice-field">
            <div className="cat-video-field-heading"><label htmlFor="cat-video-voice-performance">Voice performance</label>
              <HelpHint id="voice-performance-help" label="Voice performance help">Auto detects the form from your brief. Rhymes use meter; songs request singing and melody. Enable narration or lip-sync for voices.</HelpHint>
            </div>
            <select id="cat-video-voice-performance" value={effectiveVoice} onChange={event => { setVoiceStyle(readVoiceStyle(event.target.value)); resetGenerated() }}>
              {voiceStyles.filter(([id]) => !stillNarration || (stillNarrationVoiceStyles as readonly string[]).includes(id)).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
            {stillNarration && <small>Narration voices only — singing styles do not apply to still images.</small>}
          </div>
          {(stillNarration || effectiveNarration) && <div className="cat-video-field">
            <label htmlFor="cat-video-voice-preset">Narration voice preset</label>
            <select id="cat-video-voice-preset" value={voicePreset} onChange={event => { setVoicePreset(readVoicePreset(event.target.value)); resetGenerated() }}>
              {voicePresets.map(([id, label]) => <option key={id || 'auto'} value={id}>{label}</option>)}
            </select>
            <small>Shapes narration pace and pitch. Auto keeps the current narrator or character voice.</small>
          </div>}
          {stillNarration && <div className="cat-video-field">
            <label htmlFor="cat-video-zoom-direction">Zoom direction</label>
            <select id="cat-video-zoom-direction" value={zoomDirection} onChange={event => { setZoomDirection(readZoomDirection(event.target.value)); resetGenerated() }}>
              {zoomDirections.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
            <small>Slow zoom/parallax movement applied to each still scene.</small>
          </div>}
          {isStickFigureStyle(visualStyle) && <div className="cat-video-field">
            <label htmlFor="cat-video-stick-cast">Stick figure cast</label>
            <select id="cat-video-stick-cast" value={stickCastMode} onChange={event => { setStickCastMode(readStickCastMode(event.target.value)); resetGenerated() }}>
              {stickCastModes.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
            <small>Multiple figures get distinct line colours and accessories. No character gallery selection needed.</small>
            <label htmlFor="cat-video-stick-palette">Stick figure palette</label>
            <select id="cat-video-stick-palette" value={stickPalette} onChange={event => { setStickPalette(readStickPalette(event.target.value)); setDraftSaved(false) }}>
              {stickPalettes.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
            <small>Bold outline doodle on paper, like the stick figure tile — black &amp; white, colour, sepia, pastel or night. A palette named in your prompt is honoured too.</small>
            <label htmlFor="cat-video-stick-render">Stick figure dimension</label>
            <select id="cat-video-stick-render" value={stickRenderMode} onChange={event => { setStickRenderMode(readStickRenderMode(event.target.value)); setDraftSaved(false) }}>
              {stickRenderModes.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
            <label><input type="checkbox" checked={stickCaptions} onChange={event => { setStickCaptions(event.target.checked); setDraftSaved(false) }} /> Captions (narration line)</label>
            {stickRenderMode === '2_5d' && <>
              <label htmlFor="cat-video-stick-caption-format">Caption format</label>
              <select id="cat-video-stick-caption-format" value={stickCaptionFormat} onChange={event => { setStickCaptionFormat(readStickCaptionFormat(event.target.value)); setDraftSaved(false) }}>
                {stickCaptionFormats.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
              </select>
              <small>2.5D clean reference look: small round head, one-weight limbs, whole-body colour, no clothing by default, layered parallax set, counters HUD, background ambience, activeness-matched music and a poster thumbnail. Narration uses the installed deep narrator voice.</small>
              <label><input type="checkbox" checked={stickHud} onChange={event => { setStickHud(event.target.checked); setDraftSaved(false) }} /> HUD counters &amp; labels</label>
              <label><input type="checkbox" checked={stickMusic} onChange={event => { setStickMusic(event.target.checked); setDraftSaved(false) }} /> Activeness-matched music</label>
            </>}
          </div>}
          {!isStickFigureStyle(visualStyle) && <div className="cat-video-field">
            <label htmlFor="cat-video-image-mode">Image model</label>
            <select id="cat-video-image-mode" value={imageMode} onChange={event => { setImageMode(event.target.value as 'klein' | 'z' | 'hybrid'); setDraftSaved(false) }}>
              <option value="klein">Klein 4B only · Apache-2.0</option>
              <option value="hybrid">Hybrid: Z-Image master + Klein scenes · Apache-2.0</option>
              <option value="z" disabled={selectedIds.length > 0}>Z-Image-Turbo only · Apache-2.0{selectedIds.length ? ' (not for saved characters)' : ''}</option>
            </select>
            <small>{selectedIds.length ? 'Saved-character scenes use Klein or Hybrid so the chosen character reference conditions every scene. Z-Image only is text-to-image and can substitute a different character.' : 'Hybrid: Z-Image makes one master location reference; Klein generates scenes from master + character + prop references.'}</small>
          </div>}
          <fieldset className="cat-video-language-settings">
            <legend>Languages</legend>
            {videoLanguagesLoading ? <small>Loading supported languages…</small> : supportedVideoLanguages.length ? <>
              <select aria-label="Add a video language" value={languageToAdd} onChange={event => {
                const code = event.target.value
                setLanguageToAdd('')
                if (code) { setSelectedVideoLanguages(current => [...new Set([...current, code])]); resetGenerated() }
              }}>
                <option value="">Select a language…</option>
                {supportedVideoLanguages.filter(code => !selectedVideoLanguages.includes(code)).map(code => <option key={code} value={code}>{videoLanguageLabel(code)}</option>)}
              </select>
              <div className="cat-video-language-options" aria-live="polite">{selectedVideoLanguages.map(code => <span className="cat-video-language-chip" key={code}>{videoLanguageLabel(code)}{code === defaultVideoLanguage ? ' · Default' : ''}<button type="button" aria-label={`Remove ${videoLanguageLabel(code)}`} onClick={() => { setSelectedVideoLanguages(current => { const remaining = current.filter(item => item !== code); return remaining.length ? remaining : defaultVideoLanguage && supportedVideoLanguages.includes(defaultVideoLanguage) ? [defaultVideoLanguage] : [] }); resetGenerated() }}>×</button></span>)}</div>
            </> : <small>Add supported video languages in Settings → Video Languages.</small>}
          </fieldset>
          {plan && <button className="cat-video-text-button cat-video-return-prompt" type="button" onClick={() => setPhase('review')}>Return to generated prompt</button>}
          <div className="cat-video-field-heading cat-video-generation-flow"><strong>Generation Flow - Automatic</strong>
            <HelpHint id="generation-flow-help" label="Generation flow help">Tara chooses serial or parallel work according to available resources and continuity requirements.</HelpHint>
          </div>
          <p className="cat-video-privacy-note">Tara prepares scene images for review, then animates the approved scenes for final review and export.</p>
        </section>}
        {videoFormat !== 'storytelling' && castSection}
      </aside>
      {videoFormat === 'storytelling' && <>
        <div className="cat-video-full-width-cast">{castSection}</div>
        <div className="cat-video-prompt-actions cat-video-full-width-actions" data-generating={busy && Boolean(promptRequest.current)}>
          <button className="cat-video-primary" type="submit" disabled={generationLocked || episodeUploading || (inputMode === 'topic' && Boolean(formatError)) || !(directInput ? suppliedScript.trim() : effectiveBrief)}>{busy && promptRequest.current ? <><span className="cat-video-spinner"/> Writing the plan…{promptElapsed !== null ? ` ${promptElapsed}s` : ''}{promptElapsed !== null && promptElapsed >= 55 ? ' · planner still writing; it fails clearly rather than lowering quality' : ''}</> : directInput ? 'Generate Video' : referenceVideoIds.length ? 'Plan next episode' : 'Generate prompt'}<span aria-hidden="true">→</span></button>
          {busy && promptRequest.current && <button className="cat-video-secondary" type="button" onClick={cancelPromptGeneration}>Cancel generation</button>}
          <button className="cat-video-secondary" type="button" onClick={() => void saveDraft()} disabled={busy || episodeUploading || !(directInput ? suppliedScript.trim() : effectiveBrief) || draftSaved}>{draftSaved ? 'Draft saved' : 'Save draft'}</button>
        </div>
      </>}
      </>
    </form>}

    {phase === 'review' && plan && reviewedPlan && <div className="cat-video-review">
      <header className="cat-video-review-head"><div><p className="cat-video-eyebrow">{styleLabel} / PROMPT REVIEW</p><h2>Your video plan</h2><p>Review the generated sections and edit the final prompt before saving or generating.</p></div><button className="cat-video-secondary" type="button" onClick={() => { setPhase('brief'); setError(''); setNotice('') }}>← Edit brief</button></header>
      {notice && <div className="cat-video-notice" role="status">{notice}</div>}
      {error && <div className="cat-video-error" role="alert">{error}</div>}
      <div className="cat-video-review-grid">
        <main className="cat-video-plan-sections">
          <section className="cat-video-review-section"><div className="cat-video-review-section-heading"><span>01</span><div><h3>Format & visual style</h3><small>{aspect === '9:16' ? 'Portrait' : 'Landscape'} · {resolution} · {plan.duration_seconds}s planned · {fps} fps</small></div></div><p>{visualStyles.find(style => style.id === visualStyle)!.description} {styleLabel} is applied to every shot and visible element.</p>
            {Math.abs(Number(duration) - plan.duration_seconds) > 0.05 && <p role="status">Saved scene timeline: {Number(Number(duration).toFixed(2))}s. Dialogue timing adjusted the original plan.</p>}
            <p><strong>Duration rationale:</strong> {plan.duration_rationale || `This saved plan contains ${plan.shots.length} shots and ${plan.dialogues.reduce((n, line) => n + line.text.trim().split(/\s+/).length, 0)} dialogue words. Review the shot timings to assess the pacing.`}</p>
          </section>
          <section className="cat-video-review-section"><div className="cat-video-review-section-heading"><span>02</span><div><h3>Character continuity</h3><small>Saved character designs locked</small></div></div>
            {plan.characters.some(role => characters.some(character => character.id === characterMapping[role.name]))
              ? <ul className="cat-video-bible">{reviewedPlan.characters.map((character, index) =>
                characters.some(saved => saved.id === characterMapping[plan.characters[index].name]) && <li key={`${character.name}-${index}`}><strong>{character.name}</strong><p>{character.visual_identity}</p>{character.dialogue_style && <small>Voice / dialogue: {character.dialogue_style}</small>}</li>)}</ul>
              : <p>No characters mapped yet.</p>}
          </section>
          <section className="cat-video-review-section"><div className="cat-video-review-section-heading"><span>03</span><div><h3>Scene sequence</h3><small>{reviewedPlan.scenes.length} scene{reviewedPlan.scenes.length === 1 ? '' : 's'} · {reviewedPlan.shots.length} timed shots</small></div></div><div className="cat-video-scene-list">{reviewedPlan.scenes.map((scene, index) => <article className="cat-video-scene" key={`${scene.id}-${index}`}><div className="cat-video-scene-time">{formatDuration(scene.start_seconds)}<span>—</span>{formatDuration(scene.end_seconds)}</div><div><strong>{scene.title}</strong><small>{scene.shot_ids.length} shot{scene.shot_ids.length === 1 ? '' : 's'}</small></div></article>)}</div></section>
          <section className="cat-video-review-section"><div className="cat-video-review-section-heading"><span>04</span><div><h3>Shot direction</h3><small>Action · staging · camera · lighting</small></div></div><div className="cat-video-shot-list">{reviewedPlan.shots.map((shot, index) => <article className="cat-video-shot" key={`${shot.id}-${index}`}><div className="cat-video-shot-head"><span>SHOT {String(index + 1).padStart(2, '0')}</span><strong>{formatDuration(shot.start_seconds)}–{formatDuration(shot.end_seconds)}</strong><b>{shot.scene_title}</b></div><p>{shot.action}</p><dl><div><dt>Staging</dt><dd>{shot.staging}</dd></div><div><dt>Camera</dt><dd>{shot.camera}</dd></div><div><dt>Lighting</dt><dd>{shot.lighting}</dd></div></dl></article>)}</div></section>
          <section className="cat-video-review-section"><div className="cat-video-review-section-heading"><span>05</span><div><h3>Dialogue & lip-sync</h3><small>{stillNarration ? 'Narrated still images — no lip-sync' : effectiveLipSync ? 'Visible speaking and listener reactions' : 'Character speech is off'}</small></div></div>{reviewedPlan.dialogues.length ? <ol className="cat-video-dialogue-list">{reviewedPlan.dialogues.map((line, index) => <li key={`${line.speaker}-${line.time_seconds}-${index}`}><time>{formatDuration(line.time_seconds)}</time><span><strong>{line.speaker}</strong><q>{line.text}</q>{line.delivery && <small>{line.delivery}</small>}</span></li>)}</ol> : <p className="cat-video-muted">No character dialogue in this plan. Tara will keep the scene focused on visual storytelling.</p>}{effectiveNarration && <div className="cat-video-narration-callout"><strong>{stillNarration ? 'Narration' : 'Background narration'}</strong><p>{stillNarration ? 'The narrator tells the story over still scenes with a slow zoom. There is no character lip-sync.' : 'Voice-over cues and timing are part of the editable generation prompt below. Character speech remains separate and lip-synced.'}</p></div>}</section>
          <section className="cat-video-review-section"><div className="cat-video-review-section-heading"><span>06</span><div><h3>Sound & music direction</h3><small>Production guidance for the selected audio options</small></div></div><p>{effectiveLipSync ? 'Keep each line intelligible and synchronized to the visible speaker. ' : ''}{effectiveNarration ? 'Use a clear narrator distinct from character dialogue. ' : ''} {ambientSoundEnabled ? 'Scene sounds are mixed locally beneath voices.' : 'Scene sound mixing is off.'}</p>{ambientSoundEnabled && Boolean(reviewedPlan.soundscape?.length) && <ul>{reviewedPlan.soundscape?.map((cue, index) => <li key={index}>{cue.sound} · {cue.start_seconds.toFixed(1)}–{cue.end_seconds.toFixed(1)}s · {cue.level}</li>)}</ul>}</section>
          <section className="cat-video-review-section cat-video-prompt-editor"><div className="cat-video-review-section-heading"><span>07</span><div><h3>Complete generation prompt</h3><small>Editable · saved with the video project</small></div></div><textarea value={reviewedPrompt} rows={18} maxLength={20000} aria-label="Complete generation prompt" disabled={qualifying} onChange={event => editReviewedPrompt(event.target.value)} /><div className="cat-video-prompt-meta"><span>{reviewedPrompt.length.toLocaleString()} characters</span><span>{editablePrompt === generatedPrompt ? 'Tara generated this prompt' : 'Prompt edited'}</span></div></section>
        </main>
        <aside className="cat-video-review-actions">
          <div className="cat-video-field"><strong>Generation Flow</strong>
            <small>Automatic · Tara selects the execution method.</small>
          </div>
          {executionMode === 'parallel' && <div className="cat-video-card">
            <h3>Scene qualification</h3>
            <p>{machineProfile?.benchmark
              ? 'A compatible machine benchmark is saved. Tara will reuse its serial timing and check this video’s parallel scene join.'
              : 'The first qualification compares serial and parallel scene rendering when memory allows.'} Narration checks require timed narrator lines and may request macOS Speech Recognition permission. Lip sync uses the full-clip flow. Temporary clips are removed afterward.</p>
            {machineProfile && <small>{!machineProfile.profile.benchmark_key ? 'Machine or model identity unavailable; benchmarks cannot be reused.'
              : machineProfile.benchmark ? 'Machine benchmark ready' : 'No compatible machine benchmark yet'}</small>}
            {!draftSaved && <small>Save the prompt first.</small>}
            {qualifying
              ? <button type="button" className="cat-video-secondary" onClick={cancelQualification}>Cancel qualification</button>
              : <button type="button" className="cat-video-secondary" disabled={!projectId || !draftSaved || busy}
                  onClick={() => void qualifyScenes()}>Qualify scene generation</button>}
            {!qualifying && machineProfile?.benchmark && <button type="button" className="cat-video-text-button"
              disabled={!projectId || !draftSaved || busy} onClick={() => void qualifyScenes(true)}>Rebenchmark machine</button>}
            {qualificationMessage && <small role="status">{qualificationMessage}</small>}
            {qualifying && <div className="cat-video-qualification-progress" style={{ display: 'grid', gap: 6 }} aria-live="polite">
              <strong>{qualificationProgress?.message || 'Preparing scene qualification'}</strong>
              <progress aria-label="Scene qualification progress" max={100} style={{ width: '100%' }}
                value={qualificationProgress?.percent ?? undefined} />
              <span>{qualificationProgress?.percent != null ? `${qualificationProgress.percent}%` : 'Starting…'}</span>
              <small>Estimated remaining: {qualificationTime(qualificationProgress?.remaining_seconds ?? Math.max(5,
                qualificationProgress?.elapsed_seconds && qualificationProgress?.percent
                  ? qualificationProgress.elapsed_seconds * (100 - qualificationProgress.percent) / qualificationProgress.percent : 60))}</small>
              {qualificationProgress?.elapsed_seconds != null && <small>Elapsed: {qualificationTime(qualificationProgress.elapsed_seconds)}</small>}
            </div>}
            {sceneQualification && <div className="cat-video-generation-detail">
              <span>Result</span><strong>{sceneQualification.status.replaceAll('_', ' ')}</strong>
              {sceneQualification.serial_seconds != null && <><span>Serial render</span><strong>{sceneQualification.serial_seconds}s</strong></>}
              {sceneQualification.parallel_seconds != null && <><span>Parallel render</span><strong>{sceneQualification.parallel_seconds}s</strong></>}
              {sceneQualification.speed_gain_percent != null && <><span>Render time saved</span><strong>{sceneQualification.speed_gain_percent}%</strong></>}
              {sceneQualification.benchmark_reused && <><span>Benchmark</span><strong>Reused</strong></>}
              {sceneQualification.parallel_review_score != null && <><span>Serial / parallel continuity</span><strong>{sceneQualification.serial_review_score ?? 'Cached run'} / {sceneQualification.parallel_review_score}</strong></>}
              {sceneQualification.assembled_frame_count != null && <><span>Assembled frames</span><strong>{sceneQualification.assembled_frame_count}</strong></>}
              {sceneQualification.audio_requested && <><span>Audio checks</span><strong>{sceneQualification.audio_metrics_pass === true ? `Passed · ${sceneQualification.assembled_audio_score ?? sceneQualification.audio_score}/100` : sceneQualification.audio_metrics_pass === false ? 'Failed' : 'Not completed'}</strong></>}
              {sceneQualification.audio_strategy === 'continuous_narration' && <><span>Narration transcript</span><strong>{sceneQualification.narration_verified ? 'Matched sample' : 'Not verified'}</strong></>}
              {sceneQualification.lip_sync_diagnostic && <><span>Lip sync diagnostic</span><strong>{sceneQualification.lip_sync_diagnostic.status.replaceAll('_', ' ')}</strong>
                {sceneQualification.lip_sync_diagnostic.correlation != null && <><span>Motion/audio correlation</span><strong>{sceneQualification.lip_sync_diagnostic.correlation}</strong></>}
                {sceneQualification.lip_sync_diagnostic.offset_ms != null && <><span>Estimated offset</span><strong>{sceneQualification.lip_sync_diagnostic.offset_ms} ms</strong></>}</>}
              <small>{sceneQualification.shared_reference ? 'Shared image used.' : 'No shared image reference.'} {sceneQualification.audio_requested
                ? sceneQualification.audio_strategy === 'unsupported_lip_sync' ? 'Lip sync uses full-clip rendering until audiovisual verification is available.'
                  : sceneQualification.audio_strategy === 'unsupported_narration' ? 'Timed narrator lines in one language are required for scene rendering.'
                  : sceneQualification.audio_strategy === 'unsupported_dialogue' ? 'Character dialogue uses full-clip rendering.'
                  : 'Continuous audio is checked again during generation.'
                : sceneQualification.status === 'assembly_probe_passed' && sceneQualification.shared_reference
                  ? 'Tara will recheck eligibility before rendering scenes.'
                  : 'Full-clip rendering remains active.'}</small>
            </div>}
          </div>}
          {isStickFigureStyle(visualStyle)
            ? <div className="cat-video-card"><h3>Stick figure preview</h3><p><strong>{stickRenderMode === '2_5d' ? '2.5D' : '2D'}</strong> · {stickCastMode === 'multiple' ? 'Multiple stick figures' : 'One stick figure'} · {stickPalettes.find(([id]) => id === stickPalette)?.[1]} palette · {stickRenderModes.find(([id]) => id === stickRenderMode)?.[1]}{stickCaptions ? ' · captions on' : ''}{stickRenderMode === '2_5d' ? ` · ${stickCaptionFormats.find(([id]) => id === stickCaptionFormat)?.[1]}${stickHud ? ' · HUD' : ''}${stickMusic ? ' · music' : ''}` : ''}{voicePreset ? ` · ${voicePresets.find(([id]) => id === voicePreset)?.[1]}` : ''}. No gallery character is used at all — the stick cast comes from your brief and these settings.</p></div>
            : <CharacterMappingPanel story={plan} mapping={characterMapping} library={characters} activeRole={mappingRole}
            setActiveRole={setMappingRole} change={changeMapping} styleLabel={styleLabel} styleId={requestStyle}
            previews={mappingPreviews} onPreview={(key, id) => { setMappingPreviews(current => ({ ...current, [key]: id })); setDraftSaved(false) }}
            openCharacters={openCharacters} />}
          <div className="cat-video-card cat-video-sticky-actions"><div className="cat-video-sticky-kicker">READY WHEN YOU ARE</div><h3>Take the next step</h3><p>Your reviewed prompt is saved automatically. Generate the video when ready.</p>{unmappedRoles.length > 0 && <p role="status">Map each character above to generate the video.</p>}<button type="button" className="cat-video-primary" onClick={() => void generateVideo()} disabled={generationLocked || qualifying || promptAutoSaving || Boolean(unmappedRoles.length) || !reviewedPrompt.trim()}>{busy ? 'Preparing…' : 'Generate video'}<span aria-hidden="true">→</span></button><small role="status" className="cat-video-saved-project">{promptAutoSaving ? 'Saving prompt automatically…' : promptAutoSaveFailed ? 'Automatic save failed. Generate video will retry saving.' : draftSaved ? 'Prompt saved automatically' : 'Prompt will save when all characters are mapped.'}</small>{projectId && <><small className="cat-video-saved-project">Saved project · {title || brief.split(/[.!?\n]/)[0].slice(0, 54) || 'Category video'}</small></>}<div className="cat-video-action-divider"/><div className="cat-video-generation-detail"><span>Visual style</span><strong>{styleLabel}</strong><span>Cast</span><strong>{reviewedPlan.characters.map(character => character.name).join(', ') || 'No visible cast'}</strong><span>Length</span><strong>{duration} seconds</strong></div></div>
        </aside>
      </div>
    </div>}

    {phase === 'complete' && !comparisonStarted && generationStatus === 'idle' && projectId && <VideoSceneReview key={projectId} projectId={projectId} busy={generationLocked} plannedDuration={plan?.duration_seconds} onDuration={setDuration} onFresh={startFresh} onExport={() => void exportApprovedScenes()} />}
    {phase === 'complete' && !comparisonStarted && generationStatus !== 'complete' && generationStatus !== 'idle' && <section className="cat-video-progress-card"><span className="cat-video-progress-orbit"><i/><i/><i/></span><p className="cat-video-eyebrow">VIDEO PIPELINE</p><h2>{generationStatus === 'running' ? 'Bringing your story to life' : generationStatus === 'cancelled' ? 'Generation cancelled' : generationStatus === 'interrupted' ? 'Generation interrupted' : 'Generation needs attention'}</h2><VideoGenerationPipeline progress={progress || 'The pipeline has not started yet.'} progressPercent={progressPercent} steps={pipelineSteps} frameProgress={frameProgress} elapsedSeconds={elapsedSeconds} estimatedRemainingSeconds={estimatedRemainingSeconds} running={generationStatus === 'running'} phase={pipelineSteps.find(step => ['active', 'failed', 'cancelled'].includes(step.status))?.id || ''} currentOperation={currentOperation} operationLog={operationLog} resourceSnapshot={resourceSnapshot} reviewSummary={reviewSummary} runMetrics={runMetrics} processing={processing} itemId={projectId} activity="video" sceneProduction={sceneProductionRun} narrationRequested={effectiveNarration || effectiveLipSync} audioRequested={effectiveNarration || effectiveLipSync || ambientSoundEnabled} unifiedSteps={unifiedPipelineSteps} assemblyNeeded={assemblyNeeded} /><div className="cat-video-progress-actions">{generationStatus === 'running' ? <button className="cat-video-secondary" type="button" onClick={() => void cancelGeneration()} disabled={!jobId}>Cancel generation</button> : <button className="cat-video-primary" type="button" onClick={() => void generateVideo()} disabled={generationLocked || qualifying || !(directInput ? suppliedScript.trim() : editablePrompt.trim())}>Resume generation</button>}<button className="cat-video-secondary" type="button" disabled={generationLocked || qualifying} onClick={startFresh}>Start fresh</button></div></section>}

    {phase === 'complete' && generationStatus === 'failed' && currentOperation === 'Could not start generation' && error &&
      <div className="cat-video-error" role="alert">{error}</div>}

    {phase === 'complete' && generationStatus === 'failed' && progress.includes('Return to Brief & cast') &&
      <button className="cat-video-primary" type="button" onClick={() => {
        setPhase('brief'); setGenerationStatus('idle'); setDraftSaved(false)
        setNotice('Generate the prompt again to stage the character reading the passage.')
      }}>Regenerate reading prompt</button>}

    {phase === 'complete' && generationStatus === 'complete' && <section className="cat-video-video-result">
      <header><div><p className="cat-video-eyebrow">VIDEO</p><h2>{title || projectTitle()}</h2><p>Your generated video and project settings are saved in Recent.</p></div><button className="cat-video-secondary" type="button" onClick={() => setPhase(directInput ? 'brief' : 'review')}>{culinary ? '← Culinary script' : directInput ? '← Video Prompt' : '← Prompt review'}</button><button className="cat-video-secondary" type="button" disabled={generationLocked} onClick={startFresh}>Start fresh</button></header>
      <VideoGenerationPipeline progress={progress || 'Video generation and export completed.'} progressPercent={100} steps={pipelineSteps} frameProgress={frameProgress} elapsedSeconds={elapsedSeconds} actualDurationSeconds={actualDurationSeconds} estimatedRemainingSeconds={0} complete currentOperation={currentOperation || 'Generation complete'} operationLog={operationLog} resourceSnapshot={resourceSnapshot} reviewSummary={reviewSummary} runMetrics={runMetrics} processing={processing} itemId={projectId} activity="video" sceneProduction={sceneProductionRun} narrationRequested={effectiveNarration || effectiveLipSync} audioRequested={effectiveNarration || effectiveLipSync || ambientSoundEnabled} unifiedSteps={unifiedPipelineSteps} assemblyNeeded={assemblyNeeded} />
      {videoUrl ? <MediaVideoPlayer className="cat-video-result-player" source={videoUrl} label={title || 'Generated video'} /> : <div className="cat-video-result-unavailable">{videoPath ? 'Video generated: ' + videoPath : progress}</div>}
      {savedExports.at(-1)?.quality_review?.audio_review?.soundscape && <p role="status">
        {(() => {
          const soundscape = savedExports.at(-1)?.quality_review?.audio_review?.soundscape
          // Align with the manifest verdict: 'verified' (score
          // present, loudness in range) is a pass, never the stale
          // "need attention: mix unavailable" fall-through.
          return soundscape?.status === 'verified' ? 'Scene sounds verified.'
            : soundscape?.status === 'mixed' ? `Scene sounds mixed: ${soundscape.sounds?.join(', ') || 'planned sounds'}.`
            : soundscape?.status === 'not_requested' || soundscape?.status === 'muted' ? 'Scene sounds off.'
            : `Scene sounds need attention: ${soundscape?.reason || 'mix unavailable'}`
        })()}
      </p>}
      <div ref={setSectionMount} data-project-id={projectId} />
      {sectionMount && savedExports.length > 0 && <VideoProjectSectionUpdate mount={sectionMount} exportsData={savedExports} locked={generationLocked} onUpdated={() => void reloadExports()} />}
      {Number(duration) <= 15 ? <>
        <section className="cat-video-card">
          <h3>Run a flow comparison</h3>
          <p>Generate another version of this saved sample. Use LTX-2.5 for both flows.</p>
          <select aria-label="Comparison flow" disabled={comparisonRunning} value={comparisonMode} onChange={event => setComparisonMode(event.target.value as ExecutionMode)}>
            <option value="current">Current flow</option><option value="parallel">Parallel generation</option>
          </select>
          <button className="cat-video-secondary" type="button" disabled={generationLocked || comparisonRunning} onClick={() => void generateComparison()}>Generate comparison version</button>
          {error && <p role="alert">{error}</p>}
        </section>
        <VideoFlowComparison key={projectId} projectId={projectId} revision={savedExports.length}
          onJobStarted={id => trackVideoActivity(currentConversation.current || conversationId, id)}
          onRunningChange={running => { setComparisonRunning(running); if (running) setComparisonStarted(true) }} onVersionSaved={() => void reloadExports()} />
      </> : <section className="cat-video-card">
        <h3>Compare flows with a short sample</h3>
        <p>Prepare a 10 second New Video brief for comparison.</p>
        <button className="cat-video-secondary" type="button" onClick={prepareShortSample}>Prepare 10 second sample</button>
      </section>}
      <div className="cat-video-result-details"><div><span>Visual style</span><strong>{styleLabel}</strong></div><div><span>Format</span><strong>{aspect} · {resolution}</strong></div><div><span>Length</span><strong>{duration} seconds</strong></div><div><span>Frame rate</span><strong>{fps} fps</strong></div><div><span>Cast</span><strong>{directInput ? selectedCharacters.map(character => character.name).join(', ') || 'No saved cast' : plan?.characters.map(character => character.name).join(', ') || 'Story-specific cast'}</strong></div><div><span>Project</span><strong>{title || projectTitle()}</strong></div></div>
      <div className="cat-video-complete-actions"><button className="cat-video-primary" type="button" onClick={openVideoLibrary}>View in Videos<span aria-hidden="true">→</span></button><button className="cat-video-secondary" type="button" onClick={() => dispatchBridgeEvent(mount.ownerDocument, 'tara:open-video-studio', { view: 'new-video', newProject: true })}>Start another video</button></div>
    </section>}
    {phase === 'brief' && error && <div className="cat-video-error cat-video-brief-error" role="alert">{error}</div>}
  </div>
}
