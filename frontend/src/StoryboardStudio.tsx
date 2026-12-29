import { useEffect, useRef, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'
import MediaVideoPlayer from './MediaVideoPlayer'
import MediaThumbnail from './MediaThumbnail'
import cartoon from './assets/video-styles/cartoon-3d.jpg'
import cinematic from './assets/video-styles/stylized-3d.png'
import realistic from './assets/video-styles/photorealistic-3d.jpg'
import comic from './assets/video-styles/comic-book.jpg'
import './storyboard.css'

type Style = 'cartoon' | 'cinematic' | 'realistic' | 'comic'
type Named = { name: string; identity?: string; outfit?: string; voice_hint?: string; description?: string }
type Shot = { location: string; characters: string[]; props: string[]; action: string; camera: string; lighting: string; sound: string; duration_seconds: number; dialogue: { speaker: string; text: string }[]; narration: string }
type Plan = { characters: Named[]; locations: Named[]; props: Named[]; shots: Shot[] }
type Choice = { id?: string; voice?: string; asset?: string; media_id?: string }
type Mapping = Record<'characters' | 'locations' | 'props', Record<string, Choice>>
type Entry = { status: string; asset?: string; review?: string; review_passed?: boolean; review_version?: number; animation_review?: { status: string; reason: string }; staging?: { start: string; motion: string } }
type ActivityProgress = { stage: string; completed: number; total: number; fraction: number; detail: string }
type Project = { activity_progress?: ActivityProgress; job_kind?: string; previous_versions?: { media_id?: string; output?: string }[]; id: string; title: string; status: string; percent: number; style: Style; language: string; script?: string; mode?: string; aspect?: string; resolution?: string; fps?: number; plan?: Plan; mapping?: Mapping; shots?: Entry[]; activity?: string; error?: string; media_id?: string; output?: string; run_started_at?: number; run_finished_at?: number; last_run_seconds?: number; events: { time: number; stage: string; message: string }[]; progress: Record<string, number> }
type Character = { id: string; name: string; description?: string; storyboard_style?: Style; voice_name?: string; reference_images?: string[]; generated_media_id?: string; character_image_id?: string }
type Asset = { kind: string; label: string; style?: Style; path: string }
type Library = { projects: Pick<Project, 'id' | 'title' | 'status' | 'percent'>[]; characters: Character[]; assets: Record<string, Asset> }
type Media = { id: string; filename?: string; name?: string }
const emptyMapping = (): Mapping => ({ characters: {}, locations: {}, props: {} })
async function request<T>(body: Record<string, unknown>): Promise<T> {
  const response = await fetch('/api/storyboard', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  const result = await response.json()
  if (!response.ok) throw new Error(result.error || 'Storyboard request failed.')
  return result as T
}
const example = JSON.stringify({
  characters: [{ name: 'Mira', identity: 'Adult with dark hair', outfit: 'Practical garden jacket', voice_hint: 'Warm' }],
  locations: [{ name: 'Garden', description: 'A garden with flowering plants and a stone path' }],
  props: [{ name: 'Watering can', description: 'A metal watering can' }],
  shots: [{ location: 'Garden', characters: ['Mira'], props: ['Watering can'], action: 'Mira waters the flowers.',
    camera: 'Medium shot, slow push in', lighting: 'Morning sun', sound: 'Birdsong and water', duration_seconds: 6,
    dialogue: [{ speaker: 'Mira', text: 'These flowers need water.' }], narration: '' }]
}, null, 2)
const stages: [string, string][] = [['planning','Story planning'], ['characters','Characters'], ['locations','Locations and props'], ['images','Scene images'], ['review','Scene approval'], ['animation','Animation'], ['export','Final assembly']]

export default function StoryboardStudio({ onBack, initialId = '', initialStyle = 'cinematic', document: workspaceDocument }: { onBack: () => void; initialId?: string; initialStyle?: Style; document: Document }) {
  const [library, setLibrary] = useState<Library>({ projects: [], characters: [], assets: {} })
  const [media, setMedia] = useState<Media[]>([])
  const [project, setProject] = useState<Project | null>(null)
  const [title, setTitle] = useState('')
  const [script, setScript] = useState('')
  const [mode, setMode] = useState('brief')
  const [style, setStyle] = useState<Style>(initialStyle)
  const [aspect, setAspect] = useState('16:9')
  const [resolution, setResolution] = useState('576p')
  const [fps, setFps] = useState(24)
  const [language, setLanguage] = useState('en')
  const [voices, setVoices] = useState<string[]>([])
  const [mapping, setMapping] = useState<Mapping>(emptyMapping)
  const [planText, setPlanText] = useState('')
  const [editing, setEditing] = useState(false)
  const [previews, setPreviews] = useState<Record<string, string>>({})
  const [animationPreviews, setAnimationPreviews] = useState<Record<string, string>>({})
  const [error, setError] = useState('')
  const [sending, setSending] = useState(false)
  const [generatingFor, setGeneratingFor] = useState('')
  const [characterDescription, setCharacterDescription] = useState('')
  const [tab, setTab] = useState<'story' | 'cast' | 'video'>('story')
  const pendingConversation = useRef('')
  const previousStatus = useRef('')
  const previousStage = useRef('')
  const canEditStory = !project || project.status === 'draft' ||
    (['failed', 'interrupted', 'cancelled'].includes(project.status) && !project.plan)
  async function refresh() {
    const result = await request<Library>({ action: 'list' })
    setLibrary(result)
  }
  function accept(p: Project) {
    setProject(p)
    if (p.mapping) setMapping(p.mapping)
  }
  async function act(action: string, extra: Record<string, unknown> = {}) {
    setSending(true); setError('')
    try {
      const result = await request<{ project: Project }>({ action, id: project?.id, ...extra })
      if (result.project) accept(result.project)
      return result.project
    } catch (e) { setError(String((e as Error).message)); return null }
    finally { setSending(false) }
  }
  useEffect(() => {
    let active = true
    void (async () => {
      try {
        const result = await request<Library>({ action: 'list' })
        if (!active) return
        setLibrary(result)
        if (initialId) {
          const response = await request<{ project: Project }>({ action: 'status', id: initialId })
          if (active) {
            const p = response.project
            accept(p); setTitle(p.title); setScript(p.script || ''); setMode(p.mode || 'brief')
            setStyle(p.style); setAspect(p.aspect || '16:9'); setResolution(p.resolution || '576p')
            setFps(p.fps || 24); setLanguage(p.language)
            setTab(['complete', 'animation_review'].includes(p.status) ? 'video' : p.status === 'draft' ? 'story' : 'cast')
          }
        }
      } catch (e) { if (active) setError((e as Error).message) }
    })()
    void fetch('/api/media?kind=image').then(r => r.json()).then(r => setMedia([...(r.uploaded || []), ...(r.generated || [])])).catch(() => {})
    return () => { active = false }
  }, [initialId])
  const voiceLanguage = project?.language || language
  useEffect(() => {
    let active = true
    void request<{ voices: string[] }>({ action: 'voices', language: voiceLanguage }).then(r => { if (active) setVoices(r.voices) }).catch(() => { if (active) setVoices([]) })
    return () => { active = false }
  }, [voiceLanguage])
  useEffect(() => {
    if (!project || !['running','cancelling'].includes(project.status)) return
    const id = project.id
    const timer = window.setInterval(() => {
      void request<{ project: Project }>({ action: 'status', id }).then(r => setProject(old => old?.id === id ? r.project : old)).catch(e => setError(e.message))
    }, 1500)
    return () => window.clearInterval(timer)
  }, [project?.id, project?.status])
  useEffect(() => {
    const stage = (project?.events || []).slice(-1)[0]?.stage
    const justCompleted = previousStatus.current === 'running' && project?.status === 'complete'
    const startedAnimation = project?.status === 'running' && (stage === 'animation' || stage === 'export') &&
      previousStage.current !== 'animation' && previousStage.current !== 'export'
    previousStatus.current = project?.status || ''
    previousStage.current = stage || ''
    if (tab === 'cast' && (justCompleted || startedAnimation)) setTab('video')
  }, [project, tab])
  useEffect(() => {
    if (project?.status !== 'mapping') return
    if (project.mapping) setMapping(project.mapping)
    void refresh().catch(e => setError(e.message))
    // Refresh the library when planning or character generation finishes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project?.id, project?.status])
  const previewKey = project?.shots?.map(s => s.asset || '').join(',') || ''
  useEffect(() => {
    if (!project) return
    let active = true
    const id = project.id
    const missing = (project.shots || []).map((s, index) => ({ s, index })).filter(({ s }) => s.asset && !previews[s.asset])
    void (async () => {
      for (const { s, index } of missing) {
        try {
          const r = await request<{ image: string }>({ action: 'preview', id, index })
          if (active && s.asset) setPreviews(old => ({ ...old, [s.asset!]: r.image }))
        } catch { /* Expired images can be regenerated. */ }
      }
    })()
    return () => { active = false }
    // Reload only when the set of scene assets changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project?.id, previewKey])
  function choose(kind: keyof Mapping, name: string, value: Choice) {
    setMapping(old => ({ ...old, [kind]: { ...old[kind], [name]: value } }))
  }
  async function create(draft: boolean) {
    setSending(true); setError('')
    const settings = { title, script, mode, style, aspect, resolution, fps, language }
    try {
      let p: Project
      if (project) {
        if (title.trim() !== project.title) {
          const response = await fetch('/api/conversations/rename', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: project.id, title }) })
          if (!response.ok) throw new Error('Could not update the conversation title.')
        }
        const result = await request<{ project: Project }>({ action: draft ? 'update_draft' : 'start_plan', id: project.id, ...settings })
        p = result.project
      } else {
        if (!pendingConversation.current) pendingConversation.current = crypto.randomUUID().replaceAll('-', '')
        const response = await fetch('/api/conversations', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind: 'video', title, conversation_id: pendingConversation.current }) })
        const data = await response.json()
        if (!response.ok) throw new Error(data.error || 'Could not save the conversation.')
        const id = String(data.conversation?.id || '')
        if (!id) throw new Error('Could not save the conversation.')
        const result = await request<{ project: Project }>({ action: 'create', id, draft, ...settings, title: data.conversation.title || title })
        p = result.project
        dispatchBridgeEvent(workspaceDocument, 'tara:conversation-row-open', { id, conversation: data.conversation, preserveVideoForm: true })
      }
      accept(p); setTitle(p.title); setEditing(false); setTab('cast')
      const doc = workspaceDocument
      const heading = doc.getElementById('workspaceTitle')
      if (heading) dispatchBridgeEvent(heading, 'tara:workspace-title', { text: 'Video Studio - ' + p.title })
      dispatchBridgeEvent(doc, 'tara:storyboard-library-refresh', { id: p.id })
      dispatchBridgeEvent(doc, 'tara:conversation-list-load-request', {})
      void refresh().catch(() => {})
    } catch (e) { setError((e as Error).message) }
    finally { setSending(false) }
  }
  async function assign(id: string) {
    setSending(true); setError('')
    try {
      const r = await request<{ characters: Character[] }>({ action: 'assign_style', character_id: id, style: project?.style || style })
      setLibrary(old => ({ ...old, characters: r.characters }))
    } catch (e) { setError((e as Error).message) }
    finally { setSending(false) }
  }
  const plan = project?.plan
  const mappingLocked = project?.status !== 'mapping'
  const running = !!project && ['running','cancelling'].includes(project.status)
  const cancelButton = running && <button type="button" disabled={sending || project?.status === 'cancelling'}
    onClick={() => void act('cancel')}>{project?.status === 'cancelling' ? 'Stopping generation…' : 'Cancel generation'}</button>
  const allApproved = !!project?.shots?.length && project.shots.every(s => ['passed','approved'].includes(s.status) && (s.review_version || 0) >= 3)
  return <div className="sb-studio">
    <header className="sb-header"><div><p className="cat-video-eyebrow">VIDEO STUDIO</p><h1>Storyboard Animation</h1>
      <p>Plan, map, review and animate each scene.</p></div>
      <button onClick={onBack}>← Video categories</button></header>
    <fieldset className="sb-input-mode" disabled={!canEditStory}>
      <legend>Input type</legend>
      {([['brief','Generate story plan from brief'],['blueprint','Complete blueprint']] as const).map(([v,l]) =>
        <label key={v}><input type="radio" name="storyboard-input" checked={mode === v} onChange={() => { setMode(v); setScript('') }} /> {l}</label>)}
    </fieldset>
    <nav className="sb-stepbar" aria-label="Storyboard steps">
      {([['story','Story & settings'],['cast','Cast & locations'],['video','Video']] as const).map(([key,label],i) =>
        <button type="button" key={key} aria-current={tab === key ? 'step' : undefined}
          disabled={key !== 'story' && !project} onClick={() => setTab(key)}><i>{i+1}</i> {label}</button>)}
    </nav>
    {error && <p className="sb-error" role="alert">{error}</p>}
    {cancelButton && <div className="sb-actions" role="status"><span>{project?.activity || 'Generation in progress'}</span>{cancelButton}</div>}
    {tab === 'story' && <section id="sb-story" className="sb-card">
      <fieldset className="sb-styles"><legend>Visual style</legend>
        {([['cartoon',cartoon],['cinematic',cinematic],['realistic',realistic],['comic',comic]] as const).map(([value,thumb]) =>
          <button type="button" key={value} disabled={!canEditStory} aria-pressed={style === value} onClick={() => setStyle(value)}>
            <img src={thumb} alt="" /><strong>{value[0].toUpperCase()+value.slice(1)}</strong>
          </button>)}
      </fieldset>
      <div className="sb-section-head"><i>01</i><div><h2>Story and settings</h2><p>Define the story and output format.</p></div></div>
      <fieldset className="sb-fields" disabled={!canEditStory}>
        <label>Project title<input value={title} onChange={e => setTitle(e.target.value)} placeholder="Project title" /></label>
        <label>{mode === 'brief' ? 'Story brief' : 'Blueprint script'}<textarea rows={10} value={script} onChange={e => setScript(e.target.value)} /></label>
        {mode === 'blueprint' && <details><summary>Blueprint JSON format</summary><pre>{example}</pre><button type="button" onClick={() => setScript(example)}>Use example</button></details>}
        <div className="sb-grid">
          <label>Aspect ratio<select value={aspect} onChange={e => setAspect(e.target.value)}><option>16:9</option><option>9:16</option></select></label>
          <label>Resolution<select value={resolution} onChange={e => setResolution(e.target.value)}>{['320p','448p','576p'].map(x => <option key={x}>{x}</option>)}</select></label>
          <label>Frame rate<select value={fps} onChange={e => setFps(+e.target.value)}>{[24,25,30].map(x => <option key={x}>{x}</option>)}</select></label>
          <label>Spoken language<select value={language} onChange={e => setLanguage(e.target.value)}>{[['en','English'],['hi','Hindi'],['es','Spanish'],['fr','French'],['de','German'],['it','Italian'],['ja','Japanese'],['ko','Korean'],['zh','Chinese']].map(([v,l]) => <option key={v} value={v}>{l}</option>)}</select></label>
        </div>
      </fieldset>
      {canEditStory && <div className="sb-actions">
        <button className="sb-primary" disabled={sending || !title.trim() || !script.trim()} onClick={() => void create(false)}>{mode === 'brief' ? 'Generate prompt' : 'Map characters'}</button>
        <button disabled={sending || !title.trim() || !script.trim()} onClick={() => void create(true)}>Save draft</button>
      </div>}
    </section>}
    {project && tab === 'cast' && <>
      <section className="sb-card"><div className="sb-section-head"><i>02</i><div><h2>{project.title}</h2><p>Cast & locations · {project.style}</p></div></div>
        <p>{project.status} · {project.activity || 'Preparing'} · {project.percent}%</p>
        {project.run_started_at && <small>Last stage run: {Math.floor((project.last_run_seconds ?? (Date.now()/1000-project.run_started_at))/60)}m {Math.floor((project.last_run_seconds ?? (Date.now()/1000-project.run_started_at))%60)}s</small>}
        <progress max={100} value={project.percent} />
        {running && project.activity_progress && <div className="sb-live" role="status">
          <strong>{project.activity_progress.detail}</strong>
          <small>{project.activity_progress.completed} of {project.activity_progress.total} completed in this activity</small>
        </div>}
        <details open><summary>Progress by activity</summary><div className="sb-progress-list">{stages.map(([key,label]) => {
          const value = Math.round((project.progress[key] || 0)*100)
          return <div key={key}><span>{label}</span><progress max={100} value={value} /><strong>{value}%</strong></div>
        })}</div></details>
        <small>Open this project from Video Studio → Storyboards in the video library. You can browse other pages while it runs.</small>
        {project.error && <p className="sb-error">{project.error}</p>}
      </section>
      {project.status === 'draft' && <section className="sb-card"><h2>Draft saved</h2><p>Generate the story plan to see the required cast and locations.</p>
        <div className="sb-actions"><button onClick={() => setTab('story')}>Edit draft</button><button className="sb-primary" disabled={sending} onClick={() => void create(false)}>{mode === 'brief' ? 'Generate prompt' : 'Map characters'}</button></div>
      </section>}
      {['failed','interrupted','cancelled'].includes(project.status) && !plan && <section className="sb-card">
        <h2>Story plan needs attention</h2><p>Edit the brief or blueprint, then generate the plan again to map the cast.</p>
        <div className="sb-actions"><button onClick={() => setTab('story')}>Edit story and settings</button>
          <button className="sb-primary" disabled={sending} onClick={() => void create(false)}>{mode === 'brief' ? 'Generate prompt' : 'Map characters'}</button></div>
      </section>}
      {plan && mappingLocked && !running && <div className="sb-actions">
        <button disabled={sending} onClick={() => void act('reopen_mapping')}>Edit cast for a new version</button>
        <small>Enable mapping to change characters. Previous exports will be kept.</small>
      </div>}
        <section className="sb-library-panel" aria-label="Available character library">
          <h3>Character library · {project.style}</h3>
          <p>Choose a matching design from the library using the selector for each story character.</p>
          <div className="sb-library-grid">
            {library.characters.filter(c => c.storyboard_style === project.style || !c.storyboard_style).map(c =>
              <article className="sb-library-character" key={c.id}>
                <div className="sb-character-frame">{c.character_image_id || c.reference_images?.[0] || c.generated_media_id
                  ? <MediaThumbnail id={c.character_image_id || c.reference_images?.[0] || c.generated_media_id!} kind={c.character_image_id || c.reference_images?.[0] ? 'image' : 'video'} alt={c.name} />
                  : <span>No preview</span>}</div>
                <strong>{c.name}</strong><small>{c.storyboard_style || 'Style unassigned'}</small>
                {!c.storyboard_style && <button type="button" disabled={sending || running} onClick={() => void assign(c.id)}>Assign {project.style} style</button>}
                {!(c.reference_images?.length || c.generated_media_id) && <small>Reference image or video required</small>}
              </article>)}
          </div>
          {!library.characters.some(c => c.storyboard_style === project.style) && <p>No characters are assigned to this style yet. Assign an unclassified character or generate a new design below.</p>}
        </section>
      {!plan && <p>Generate the story plan to map library characters to named roles.</p>}
      {plan && <section id="sb-cast" className="sb-card"><div className="sb-section-head"><i>02</i><div><h2>Map characters and locations</h2><p>Match each story character to a library design or generate a new one.</p></div></div>
        <button disabled={mappingLocked} onClick={() => { setEditing(!editing); setPlanText(JSON.stringify(plan,null,2)) }}>{editing ? 'Close editor' : 'Edit story plan'}</button>
        {editing && <><textarea rows={16} value={planText} onChange={e => setPlanText(e.target.value)} /><button onClick={() => {
          try { const updated = JSON.parse(planText); void act('update_plan', { plan: updated }).then(p => { if (p) setEditing(false) }) }
          catch { setError('Invalid JSON.') }
        }}>Save plan</button></>}
        <h3>Story characters</h3>
        {!plan.characters.length && <p>This story has no named characters.</p>}
        {plan.characters.map(c => <div className="sb-row" key={c.name}><strong>{c.name}</strong><small>{c.identity} · {c.outfit}</small>
          <label>Map {c.name} to a library character
            <select disabled={sending || mappingLocked} value={mapping.characters[c.name]?.id || ''} onChange={e =>
              choose('characters', c.name, { id: e.target.value, voice: library.characters.find(x => x.id === e.target.value)?.voice_name || '' })}>
              <option value="">Select a character</option>
              {library.characters.filter(x => x.storyboard_style === project.style).map(x =>
                <option key={x.id} value={x.id} disabled={!(x.reference_images?.length || x.generated_media_id)}>{x.name}</option>)}
            </select>
          </label>
          {mapping.characters[c.name]?.id && <small>Mapped to {library.characters.find(x => x.id === mapping.characters[c.name]?.id)?.name || 'library character'}</small>}
          <button type="button" disabled={sending || mappingLocked} onClick={() => {
            setGeneratingFor(generatingFor === c.name ? '' : c.name)
            setCharacterDescription(c.identity || '')
          }}>{generatingFor === c.name ? 'Close character request' : 'Request a new character'}</button>
          {generatingFor === c.name && <div className="sb-character-request">
            <label>Character appearance for {c.name}<textarea rows={3} value={characterDescription} onChange={e => setCharacterDescription(e.target.value)} /></label>
            <small>New reference views will use the {project.style} style and the story outfit.</small>
            <button className="sb-primary" disabled={sending || mappingLocked} onClick={() => void act('generate_character', {
              name: c.name, description: characterDescription, mapping
            }).then(p => { if (p) setGeneratingFor('') })}>Generate {c.name}</button>
          </div>}
          <label>Voice<select disabled={mappingLocked} value={mapping.characters[c.name]?.voice || ''} onChange={e => choose('characters',c.name,{ ...mapping.characters[c.name], voice: e.target.value })}>
            <option value="">Character voice / automatic</option>{voices.map(v => <option key={v}>{v}</option>)}</select></label>
        </div>)}
        {(['locations','props'] as const).map(kind => <div key={kind}><h3>{kind === 'locations' ? 'Locations' : 'Props and tools'}</h3>
          {plan[kind].map(item => {
            const choice = mapping[kind][item.name] || {}
            const value = choice.asset ? 'asset:'+choice.asset : choice.media_id ? 'media:'+choice.media_id : ''
            return <div className="sb-row" key={item.name}><strong>{item.name}</strong><small>{item.description}</small>
              <label>Reference image<select disabled={mappingLocked} value={value} onChange={e => {
                const v = e.target.value
                choose(kind,item.name,v.startsWith('asset:') ? { asset: v.slice(6) } : v.startsWith('media:') ? { media_id: v.slice(6) } : {})
              }}><option value="">Generate from story</option>
                {Object.entries(library.assets).filter(([,a]) => a.kind === 'image' && a.style === project.style).map(([k,a]) => <option key={k} value={'asset:'+k}>{a.label}</option>)}
                {media.map(m => <option key={m.id} value={'media:'+m.id}>{m.filename || m.name || m.id}</option>)}
              </select></label></div>
          })}</div>)}
        {!mappingLocked && <div className="sb-actions">
          <button className="sb-primary" disabled={sending || running || editing} onClick={() => void act('prepare',{ mapping })}>Generate video</button>
          <button disabled={sending || running || editing} onClick={() => void act('save_mapping',{ mapping })}>Save cast and locations</button>
        </div>}
      </section>}
      {!!project.shots?.some(s => s.asset) && plan && <section id="sb-review" className="sb-card"><div className="sb-section-head"><i>03</i><div><h2>Scene review</h2><p>Check characters, props, setting, pose and lighting. Camera motion, dialogue and sound are added during animation.</p></div></div>
        {!allApproved && !running && <p className="sb-review-notice">This storyboard needs scene approval before video generation. Review the flagged scenes below.</p>}
        <div className="sb-scenes">{project.shots.map((s,i) => <article className="sb-row" key={i}>
          {s.asset && previews[s.asset] && <img className="sb-preview" src={previews[s.asset]} alt={'Scene '+(i+1)} />}
          <strong>Scene {i+1} · {s.status}</strong><p>{plan.shots[i]?.action}</p><small>{s.review}</small>
          {s.staging && <details><summary>Planned movement</summary><p>{s.staging.motion}</p></details>}
          {s.asset && !running && (s.review_version || 0) < 3 && <div className="sb-actions">
              <small>This frame needs a review for the selected visual style before animation.</small>
              <button disabled={sending} onClick={() => void act('recheck',{ index:i })}>Recheck scene style</button>
              <button disabled={sending} onClick={() => void act('regenerate',{ index:i })}>Regenerate flagged scene</button>
            </div>}
          {s.asset && !running && s.status === 'approved' && s.review_passed === false && (s.review_version || 0) >= 3 &&
            <div className="sb-actions"><small>This frame was approved after a visual warning.</small>
              <button disabled={sending} onClick={() => void act('regenerate',{ index:i })}>Regenerate flagged scene</button></div>}
          {s.asset && !['passed','approved'].includes(s.status) && !running && <div className="sb-actions">
            <button disabled={sending} onClick={() => void act('approve',{ index:i })}>Approve manually</button>
            <button disabled={sending} onClick={() => void act('regenerate',{ index:i })}>Regenerate scene</button></div>}
        </article>)}</div>
        {allApproved && !running && project.status !== 'complete' && <><p>Scene images are ready. Generate video to animate each scene and assemble the final film.</p><button id="sb-video" className="sb-primary" disabled={sending} onClick={() => void act('render').then(p => { if (p) setTab('video') })}>Generate video</button></>}
      </section>}
      {plan && ['failed','interrupted','cancelled'].includes(project.status) && <button disabled={sending} onClick={() => void act('resume')}>Resume from saved assets</button>}
    </>}
    {project && tab === 'video' && <>
      {project.status === 'animation_review' && <section className="sb-card">
        <h2>Review animations</h2><p>These scenes need a decision about action or visual continuity.</p>
        <div className="sb-scenes">{project.shots?.map((entry, index) => entry.animation_review?.status === 'needs_review' && <article className="sb-row" key={index}>
          <strong>Scene {index + 1}</strong><p>{entry.animation_review.reason}</p>
          {animationPreviews[project.id+':'+index] && <video className="sb-player" controls src={animationPreviews[project.id+':'+index]} />}
          <div className="sb-actions">
            <button disabled={sending} onClick={() => {
              void request<{ video: string }>({ action: 'animation_preview', id: project.id, index })
                .then(r => setAnimationPreviews(old => ({ ...old, [project.id+':'+index]: r.video })))
                .catch(e => setError(e.message))
            }}>Preview animation</button>
            <button disabled={sending} onClick={() => void act('approve_animation', { index })}>Approve animation</button>
            <button disabled={sending} onClick={() => {
              setAnimationPreviews(old => { const next = { ...old }; delete next[project.id+':'+index]; return next })
              void act('retry_animation', { index })
            }}>Regenerate animation</button>
          </div>
        </article>)}</div>
      </section>}
      {project.status !== 'complete' && <section className="sb-card"><h2>Video</h2><p>{project.activity || project.status}</p>
        <progress max={100} value={project.percent} />{project.error && <p className="sb-error">{project.error}</p>}
        {['failed','interrupted','cancelled'].includes(project.status) && <button disabled={sending} onClick={() => void act('resume')}>Resume from saved assets</button>}
        {!running && <button onClick={() => setTab('cast')}>Return to cast and scene review</button>}
      </section>}
      {project.status === 'complete' && <section id="sb-video" className="sb-card"><div className="sb-section-head"><i>04</i><div><h2>Final video</h2><p>Export completed.</p></div></div>
        {project.media_id && <MediaVideoPlayer source={'/api/media/'+project.media_id+'/content'} label={project.title} className="sb-player" />}
        <p>{project.output}</p></section>}
      {project.previous_versions?.map((version, index) => version.media_id && <section className="sb-card" key={version.media_id}>
        <h2>Previous video · version {index + 1}</h2>
        <MediaVideoPlayer source={'/api/media/'+version.media_id+'/content'} label={project.title + ' previous version'} className="sb-player" />
        <p>{version.output}</p>
      </section>)}
    </>}
    {project && <section className="sb-card"><details><summary>Operation log · {project.events.length} entries</summary>
        <ol className="sb-log">{[...project.events].reverse().map((e,i) => <li key={i}>{new Date(e.time*1000).toLocaleTimeString()} · {e.stage} · {e.message}</li>)}</ol>
      </details></section>}
  </div>
}
