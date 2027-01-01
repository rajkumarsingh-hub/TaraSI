import { useCallback, useEffect, useState } from 'react'
import type { ScenePipeline } from './SceneProductionProgress'

type Scene = {
  start: number; end: number; shot: { scene_title?: string; title?: string; action?: string }
  image_status: string; video_status: string; image_review?: string; video_review?: string
  audio_review?: { status?: string }; soundscape?: { status?: string; reason?: string }
  identity_score?: Record<string, number | string>; lip_review?: Record<string, number | string>
  lip_diagnostic?: { status: string; correlation?: number; offset_ms?: number; face_coverage?: number }
  boundary_review?: { status: string; output_score?: { identity: number; physical_continuity: number; framing: number } }
  image_note?: string; video_note?: string; revision?: number; image_asset?: unknown; video_asset?: unknown
}
type Design = { id: string; name: string; kind: string }
type Production = { status: string; message?: string; scenes: Scene[]; designs?: Design[]; duration?: number; pipeline?: ScenePipeline; poster?: { file: string; title?: string; width?: number; height?: number } }
type Ref = { id: string; name: string; kind: string; suffix: string; use_audio?: boolean }
type Props = { projectId: string; busy: boolean; plannedDuration?: number; onExport: () => void; onFresh: () => void; onDuration: (value: string) => void }

async function request(projectId: string, action: string, extra: Record<string, unknown> = {}) {
  const response = await fetch('/api/video/production', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ project_id: projectId, action, ...extra }),
  })
  const result = await response.json()
  if (!response.ok) throw new Error(result.error || 'Scene production could not be completed.')
  return result
}

async function upload(projectId: string, file: File): Promise<Ref> {
  const begin = await request(projectId, 'upload_begin', { name: file.name, size: file.size })
  for (let offset = 0; offset < file.size; offset += 240000) {
    const bytes = new Uint8Array(await file.slice(offset, offset + 240000).arrayBuffer())
    let binary = ''
    for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i])
    await request(projectId, 'upload_chunk', { upload_id: begin.upload_id, offset, data: btoa(binary) })
  }
  return (await request(projectId, 'upload_finish', { upload_id: begin.upload_id })).reference as Ref
}

export default function VideoSceneReview({ projectId, busy, plannedDuration, onExport, onFresh, onDuration }: Props) {
  const [production, setProduction] = useState<Production | null>(null)
  const [sceneIndex, setSceneIndex] = useState(0)
  const [stage, setStage] = useState<'image' | 'video'>('image')
  const [preview, setPreview] = useState('')
  const [note, setNote] = useState('')
  const [files, setFiles] = useState<File[]>([])
  const [allScenes, setAllScenes] = useState(false)
  const [mixAudio, setMixAudio] = useState(false)
  const [carryContinuity, setCarryContinuity] = useState(true)
  const [fileKey, setFileKey] = useState(0)
  const [working, setWorking] = useState(false)
  const [error, setError] = useState('')
  const [designIndex, setDesignIndex] = useState(0)
  const [designImages, setDesignImages] = useState<string[]>([])
  const [designNote, setDesignNote] = useState('')

  useEffect(() => {
    if (production?.duration) onDuration(String(Number(production.duration.toFixed(2))))
  }, [production?.duration, onDuration])

  useEffect(() => { setSceneIndex(0); setStage('image'); setPreview(''); setError('') }, [projectId])
  useEffect(() => {
    if (production?.scenes.length && sceneIndex >= production.scenes.length) setSceneIndex(0)
  }, [production?.scenes.length, sceneIndex])
  useEffect(() => {
    setNote(''); setFiles([]); setAllScenes(false); setMixAudio(false)
    setCarryContinuity(true); setFileKey(k => k + 1)
  }, [sceneIndex, stage, projectId])

  const refresh = useCallback(async () => {
    const result = await request(projectId, 'status') as Production
    setProduction(result)
    return result
  }, [projectId])

  useEffect(() => {
    let live = true
    let timer = 0
    const poll = async () => {
      try {
        const result = await request(projectId, 'status') as Production
        if (!live) return
        setProduction(result)
        if (result.status === 'working' || result.status === 'cancelling') timer = window.setTimeout(poll, 1800)
      } catch (reason) {
        if (live) setError(reason instanceof Error ? reason.message : 'Could not load scene review.')
      }
    }
    void poll()
    return () => { live = false; window.clearTimeout(timer) }
  }, [projectId, production?.status === 'working', production?.status === 'cancelling'])

  const scene = production?.scenes[sceneIndex]
  const design = production?.designs?.[designIndex]
  useEffect(() => {
    let live = true
    setDesignImages([])
    setDesignNote('')
    if (production?.status !== 'reference_review' || !design) return () => { live = false }
    void Promise.all([false, true].map(sheet => request(projectId, 'design_preview', { design_id: design.id, sheet })))
      .then(results => { if (live) setDesignImages(results.map(r => 'data:' + r.mime + ';base64,' + r.data)) })
      .catch(reason => { if (live) setError(reason instanceof Error ? reason.message : 'Reference preview unavailable.') })
    return () => { live = false }
  }, [projectId, production?.status, design?.id])
  const available = stage === 'image' ? scene && ['ready', 'approved'].includes(scene.image_status)
    : scene && ['ready', 'approved'].includes(scene.video_status)
  const revision = scene?.revision || 0
  useEffect(() => {
    let live = true
    setPreview('')
    if (!available) return () => { live = false }
    void request(projectId, 'preview', { scene: sceneIndex, kind: stage }).then(result => {
      if (live) setPreview('data:' + result.mime + ';base64,' + result.data)
    }).catch(reason => { if (live) setError(reason instanceof Error ? reason.message : 'Preview unavailable.') })
    return () => { live = false }
  }, [projectId, sceneIndex, stage, Boolean(available), revision, production?.status, JSON.stringify(scene?.image_asset || ''), JSON.stringify(scene?.video_asset || '')])

  const perform = async (action: string, extra: Record<string, unknown> = {}) => {
    setWorking(true); setError('')
    try {
      await request(projectId, action, extra)
      await refresh()
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Scene operation failed.') }
    finally { setWorking(false) }
  }

  const revise = async () => {
    setWorking(true); setError('')
    try {
      const refs: Ref[] = []
      for (const file of files) {
        const ref = await upload(projectId, file)
        if (stage === 'video' && mixAudio && ref.kind === 'audio') ref.use_audio = true
        refs.push(ref)
      }
      await request(projectId, 'revise_' + stage, { scene: sceneIndex, note, references: refs,
        all_scenes: allScenes, carry_continuity: carryContinuity })
      setNote(''); setFiles([]); setAllScenes(false); setMixAudio(false)
      setFileKey(k => k + 1)
      await refresh()
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not revise this scene.') }
    finally { setWorking(false) }
  }

  const locked = working || busy || production?.status === 'working' || production?.status === 'cancelling'
  const imageReady = Boolean(production?.scenes.length && production.scenes.every(s => ['ready', 'approved'].includes(s.image_status)))
  const videoReady = Boolean(production?.scenes.length && production.scenes.every(s => ['ready', 'approved'].includes(s.video_status)))

  return <section className="cat-video-card cat-scene-review">
    <p className="cat-video-eyebrow">SCENE PRODUCTION</p>
    <h2>{stage === 'image' ? 'Review scene images' : 'Review scene animations'}</h2>
    <p role="status">{production?.message || 'Prepare the scene images to begin.'}</p>
    {production?.duration && <p>Measured video duration: {Number(production.duration.toFixed(2))} seconds
      {plannedDuration != null && Math.abs(production.duration - plannedDuration) > 0.05 &&
        <> · Prompt plan: {plannedDuration}s. Dialogue timing changed the saved scene timeline.</>}</p>}
    {error && <p role="alert" className="cat-video-error">{error}</p>}
    {production?.status === 'empty' && <button className="cat-video-primary" disabled={locked} onClick={() => void perform('prepare')}>Prepare scene images</button>}
    {production?.status === 'stale' && <button className="cat-video-primary" disabled={locked} onClick={() => void perform('prepare')}>Prepare updated scenes</button>}
    {production?.status === 'working' && <button className="cat-video-secondary" disabled={working}
      onClick={() => void perform('cancel')}>Cancel scene work</button>}
    {production?.status === 'reference_review' && design && <div className="cat-scene-review-edit">
      <h3>Reference sheets</h3>
      <label>Design <select value={designIndex} onChange={e => setDesignIndex(Number(e.target.value))}>
        {production.designs!.map((d, i) => <option key={d.id} value={i}>{d.kind} · {d.name}</option>)}
      </select></label>
      {designImages.map((src, i) => <figure key={i}><img className="cat-scene-review-preview" src={src}
        alt={i ? 'Reference views' : 'Canonical design'} /><figcaption>{i ? 'Reference views' : 'Canonical design'}</figcaption></figure>)}
      <label>Design changes<textarea value={designNote} maxLength={4000} onChange={e => setDesignNote(e.target.value)}
        placeholder="Describe changes to this design…" /></label>
      <button className="cat-video-secondary" disabled={locked || !designNote.trim()}
        onClick={() => void perform('revise_design', { design_id: design.id, note: designNote })}>Revise design</button>
      <button className="cat-video-primary" disabled={locked} onClick={() => void perform('approve_designs')}>Approve reference sheets</button>
    </div>}
    {Boolean(production?.scenes.length) && production?.status !== 'reference_review' && <>
      {Boolean(production?.designs?.length) && !locked && <button className="cat-video-secondary"
        onClick={() => { setDesignIndex(0); void perform('review_designs') }}>Review reference sheets</button>}
      <div className="cat-scene-review-nav">
        <label>Scene <select value={sceneIndex} onChange={e => setSceneIndex(Number(e.target.value))}>
          {production!.scenes.map((s, i) => <option value={i} key={i}>{i+1} · {s.shot.scene_title || s.shot.title || 'Scene'}</option>)}
        </select></label>
        <button className="cat-video-secondary" aria-pressed={stage === 'image'} onClick={() => setStage('image')}>Image</button>
        <button className="cat-video-secondary" aria-pressed={stage === 'video'} disabled={!scene || !['ready', 'approved'].includes(scene.video_status)}
          onClick={() => setStage('video')}>Animation</button>
      </div>
      {preview ? stage === 'image' ? <img className="cat-scene-review-preview" src={preview} alt={'Scene ' + (sceneIndex+1)} />
        : <video className="cat-scene-review-preview" src={preview} controls playsInline /> : <p>Preview not available yet.</p>}
      {production?.poster?.file && production.poster.width && production.poster.height && <p>Poster thumbnail: {production.poster.file} · {production.poster.width}×{production.poster.height}{production.poster.title ? ' · ' + production.poster.title : ''}</p>}
      {scene && <p>{stage === 'image' ? scene.image_review : scene.video_review}</p>}
      {stage === 'video' && scene?.audio_review?.status && <p>Speech review: {scene.audio_review.status.replaceAll('_', ' ')}</p>}
      {stage === 'video' && scene?.soundscape?.status && <p>Soundscape: {scene.soundscape.status.replaceAll('_', ' ')}{scene.soundscape.reason ? ' · ' + scene.soundscape.reason : ''}</p>}
      {stage === 'video' && scene?.identity_score && <p>Identity estimate: {scene.identity_score.identity ?? 'unavailable'} · Physical continuity: {scene.identity_score.physical_continuity ?? 'unavailable'}</p>}
      {stage === 'video' && scene?.lip_review && <p>Lip motion: {String(scene.lip_review.status).replaceAll('_', ' ')}{scene.lip_review.mouth_motion != null ? ' · ' + scene.lip_review.mouth_motion + '/100' : ''}</p>}
      {stage === 'video' && scene?.lip_diagnostic && <p>Audio and mouth timing diagnostic: {scene.lip_diagnostic.correlation != null
        ? 'correlation ' + scene.lip_diagnostic.correlation + ' · offset ' + scene.lip_diagnostic.offset_ms + ' ms'
        : scene.lip_diagnostic.status.replaceAll('_', ' ')} · advisory</p>}
      {stage === 'video' && scene?.boundary_review && <p>Boundary: {scene.boundary_review.status.replaceAll('_', ' ')}
        {scene.boundary_review.output_score ? ' · Continuity ' + scene.boundary_review.output_score.physical_continuity + '/100' : ''}</p>}
      {scene && available && <div className="cat-scene-review-edit">
        <label>Improvement instructions<textarea value={note} maxLength={4000} onChange={e => setNote(e.target.value)}
          placeholder="Describe what should change and what to preserve…" /></label>
        <label>Temporary references<input key={fileKey} type="file" multiple
          accept={stage === 'image' ? '.png,.jpg,.jpeg,.webp' : '.png,.jpg,.jpeg,.webp,.mp4,.mov,.webm,.m4v,.wav,.mp3,.m4a,.aiff,.aif,.flac,.ogg'}
          onChange={e => {
            const next = Array.from(e.target.files || [])
            if (next.length > 4 || next.some(f => f.size > 100*1024*1024)) {
              setError('Choose up to four files, each under 100 MB.'); setFiles([]); e.target.value = ''; return
            }
            setError(''); setFiles(next)
          }} /></label>
        {stage === 'video' && files.some(f => /\.(wav|mp3|m4a|aiff|aif|flac|ogg)$/i.test(f.name)) &&
          <label><input type="checkbox" checked={mixAudio} onChange={e => setMixAudio(e.target.checked)} /> Mix attached audio into this scene</label>}
        <label><input type="checkbox" checked={allScenes} onChange={e => setAllScenes(e.target.checked)} /> Apply instructions and references to all scenes</label>
        {stage === 'image' && !allScenes && <label><input type="checkbox" checked={carryContinuity}
          onChange={e => setCarryContinuity(e.target.checked)} /> Carry design changes into later shots of this scene</label>}
        <button className="cat-video-secondary" disabled={locked || (!note.trim() && !files.length)} onClick={() => void revise()}>Regenerate {stage === 'image' ? 'image' : 'animation'}</button>
      </div>}
      <div className="cat-video-progress-actions">
        {production?.status === 'image_review' && imageReady && <button className="cat-video-primary" disabled={locked}
          onClick={() => { setStage('video'); void perform('approve_images') }}>Approve images and animate</button>}
        {production?.status === 'video_review' && videoReady && <button className="cat-video-primary" disabled={locked}
          onClick={() => { setStage('video'); void perform('approve_videos') }}>Approve animations</button>}
        {production?.status === 'ready' && <button className="cat-video-primary" disabled={locked} onClick={onExport}>Export final video</button>}
        {['error', 'interrupted'].includes(production?.status || '') && <button className="cat-video-primary" disabled={locked}
          onClick={() => void perform('prepare')}>Resume scene preparation</button>}
      </div>
    </>}
    {production?.status === 'error' && !production.scenes.length && <button className="cat-video-primary" disabled={locked}
      onClick={() => void perform('prepare')}>Retry preparation</button>}
    {production && production.status !== 'empty' && production.status !== 'cancelling' && <>
      <button className="cat-video-secondary" disabled={locked} onClick={onFresh}>Start fresh</button>
    </>}
  </section>
}
