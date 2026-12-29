import { useEffect, useRef, useState, type CSSProperties, type FormEvent } from 'react'
import { createPortal } from 'react-dom'
import { dispatchBridgeEvent } from './bridgeEvent'
import { requestConfirmation } from './confirmRequest'
import { requestTextInput } from './adminRequests'
import MediaThumbnail from './MediaThumbnail'
import { downloadMediaFile, useMediaObjectUrl } from './useMediaObjectUrl'
import { MediaCard } from './VideoMediaGroup'
import { useDismissibleStudioMenus } from './useDismissibleStudioMenus'
import StoryboardImageGallery from './StoryboardImageGallery'
import { characterVisualStyle } from './CharacterVisualStylePicker'
import ImageGenerationPipeline, { type ImagePipelineState } from './ImageGenerationPipeline'

type ImageItem = { id: string; filename: string; url: string; width?: number; height?: number; source?: string }
type SavedCharacter = { id: string; name: string; storyboard_style?: string; video_specs?: Record<string, string> }
type Library = { id: string; name: string }
type LibraryState = { libraries: Library[]; memberships: Record<string, string> }
type Job = ImagePipelineState & { id: string; status: 'queued' | 'running' | 'cancelling' | 'complete' | 'failed' | 'cancelled'; started_at: number; media?: ImageItem }
const recent = { id: 'recent', name: 'Recent' }
const imageLibrary = { id: 'images', name: 'Images' }
const storageKey = 'tara.image-studio.libraries.v1'
const jobKey = 'tara.image-studio.job.v1'
const jobFolderKey = 'tara.image-studio.job-folder.v1'
const jobLabelKey = 'tara.image-studio.job-label.v1'

async function api<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, { cache: 'no-store', ...options })
  const body = await response.json()
  if (!response.ok) throw new Error(body.error || 'Image Studio request failed.')
  return body as T
}
function post<T>(url: string, body: unknown = {}) {
  return api<T>(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
}
function readLibraries(): LibraryState {
  try {
    const value = JSON.parse(localStorage.getItem(storageKey) || '{}') as LibraryState
    return { libraries: Array.isArray(value.libraries) ? value.libraries.filter(x => x.id && x.id !== 'recent' && x.id !== 'images' && x.name) : [], memberships: value.memberships || {} }
  } catch { return { libraries: [], memberships: {} } }
}
function Icon({ name }: { name: 'new' | 'image' | 'folder' | 'open' }) {
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {name === 'new' ? <><rect x="3" y="4" width="15" height="16" rx="2"/><path d="m4 16 4-4 3 3 3-3 4 4M19 3v6m-3-3h6"/></> :
      name === 'image' ? <><rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="8.5" cy="9" r="1.5"/><path d="m4 17 5-5 4 4 3-3 4 4"/></> :
      name === 'open' ? <><path d="M3 16V6a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v2"/><path d="M6 10h15l-3 9H3z"/></> :
      <><path d="M3 6a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M3 9h18"/></>}
  </svg>
}

export default function ImageStudio({ mount, sidebar }: { mount: HTMLElement; sidebar: HTMLElement }) {
  useDismissibleStudioMenus(mount)
  const doc = mount.ownerDocument
  const [view, setView] = useState<'new' | 'library'>('new')
  const [folder, setFolder] = useState('images')
  const [library, setLibrary] = useState(readLibraries)
  const [expanded, setExpanded] = useState<Record<string, boolean>>({ recent: true })
  const [images, setImages] = useState<ImageItem[]>([])
  const [error, setError] = useState('')
  const [adding, setAdding] = useState(false)
  const [folderName, setFolderName] = useState('')
  const [prompt, setPrompt] = useState('')
  const [name, setName] = useState('')
  const [style, setStyle] = useState('cinematic')
  const [aspect, setAspect] = useState('1:1')
  const [subject, setSubject] = useState('scene')
  const [reference, setReference] = useState('')
  const [characters, setCharacters] = useState<SavedCharacter[]>([])
  const [sceneCharacter, setSceneCharacter] = useState('')
  const [mode, setMode] = useState<'generate' | 'edit' | 'variation'>('generate')
  const [job, setJob] = useState<Job | null>(() => {
    try { const id = localStorage.getItem(jobKey); return id ? { id, status: 'running', started_at: Date.now() / 1000 } : null } catch { return null }
  })
  const [starting, setStarting] = useState(false)
  const [imageModel, setImageModel] = useState<{ ready: boolean; name: string; downloaded_bytes: number; total_bytes: number } | null>(null)
  const [pendingImage, setPendingImage] = useState<{ label: string; folder: string } | null>(() => {
    try {
      const label = localStorage.getItem(jobLabelKey)
      return label && localStorage.getItem(jobKey) ? { label, folder: localStorage.getItem(jobFolderKey) || 'recent' } : null
    } catch { return null }
  })
  const [selected, setSelected] = useState<ImageItem | null>(null)
  const [preview, setPreview] = useState(false)
  const [addingUpload, setAddingUpload] = useState(false)
  const uploadInput = useRef<HTMLInputElement>(null)
  const [now, setNow] = useState(Date.now())
  const folders = [imageLibrary, recent, ...library.libraries]
  const currentFolder = folders.find(item => item.id === folder) || imageLibrary
  const busy = starting || job?.status === 'queued' || job?.status === 'running' || job?.status === 'cancelling'

  useEffect(() => {
    let active = true
    const refresh = () => { void api<NonNullable<typeof imageModel>>('/api/image-studio/model').then(model => { if (active) setImageModel(model) }).catch(() => {}) }
    refresh()
    const timer = window.setInterval(refresh, 15000)
    return () => { active = false; window.clearInterval(timer) }
  }, [view])

  useEffect(() => {
    const load = () => { void api<{ characters: SavedCharacter[] }>('/api/video/characters')
      .then(result => setCharacters(result.characters || [])).catch(() => setCharacters([])) }
    load()
    mount.ownerDocument.addEventListener('tara:video-character-data', load)
    return () => mount.ownerDocument.removeEventListener('tara:video-character-data', load)
  }, [mount])

  const loadImages = async () => {
    try {
      const data = await api<{ uploaded: ImageItem[]; generated: ImageItem[] }>('/api/media?kind=image')
      setImages([...data.generated, ...data.uploaded].reverse())
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }
  const open = (next: 'new' | 'library', id = next === 'library' ? 'images' : 'recent') => {
    dispatchBridgeEvent(doc, 'tara:open-image-studio', { view: next, folderId: id })
  }
  useEffect(() => {
    const onOpen = (event: Event) => {
      const detail = (event as CustomEvent<{ view?: string; folderId?: string }>).detail
      const next = detail?.view === 'library' ? 'library' : 'new'
      const requested = detail?.folderId || (next === 'library' ? 'images' : 'recent')
      const destination = next === 'library' && requested === 'recent' ? 'images' : requested
      setView(next); setFolder(destination); setError(''); setSelected(null); setPreview(false)
      setExpanded(current => ({ ...current, [destination]: true }))
      const title = doc.getElementById('workspaceTitle')
      const subtitle = doc.getElementById('workspaceSubtitle')
      if (title) dispatchBridgeEvent(title, 'tara:workspace-title', { text: 'Image Studio - ' + (next === 'new' ? 'New Image' : 'Images') })
      if (subtitle) dispatchBridgeEvent(subtitle, 'tara:workspace-subtitle', { text: next === 'new' ? 'Generate or edit a local image.' : 'Browse and organize your images.' })
      void loadImages()
    }
    doc.addEventListener('tara:open-image-studio', onOpen)
    return () => doc.removeEventListener('tara:open-image-studio', onOpen)
  }, [doc])
  useEffect(() => { try { localStorage.setItem(storageKey, JSON.stringify(library)) } catch { /* session only */ } }, [library])
  const jobId = job?.id
  const jobStatus = job?.status
  useEffect(() => {
    if (!jobId || !jobStatus || !['queued', 'running', 'cancelling'].includes(jobStatus)) return
    let active = true
    const poll = async () => {
      try {
        const next = await api<Job>('/api/image-studio/jobs/' + jobId)
        if (!active) return
        setJob(next)
        if (!['queued', 'running', 'cancelling'].includes(next.status)) {
          localStorage.removeItem(jobKey)
          localStorage.removeItem(jobLabelKey)
          setPendingImage(null)
          if (next.status === 'complete') {
            const destination = localStorage.getItem(jobFolderKey)
            if (destination && next.media) {
              const id = next.media.id
              setLibrary(current => (destination === 'images' || current.libraries.some(f => f.id === destination))
                ? { ...current, memberships: { ...current.memberships, [id]: destination } } : current)
            }
            void loadImages(); setMode('generate'); setReference(''); setPrompt(''); setName('')
          }
          localStorage.removeItem(jobFolderKey)
          if (next.status === 'failed') setError(next.error || 'Image generation failed.')
        }
      } catch (e) {
        if (active) { setError(e instanceof Error ? e.message : String(e)); localStorage.removeItem(jobKey); localStorage.removeItem(jobLabelKey); setPendingImage(null); setJob(null) }
      }
    }
    void poll()
    const timer = window.setInterval(() => { void poll(); setNow(Date.now()) }, 1500)
    return () => { active = false; window.clearInterval(timer) }
  }, [jobId, jobStatus])
  useEffect(() => {
    if (!selected) return
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') { setSelected(null); setPreview(false) } }
    doc.addEventListener('keydown', onKey)
    return () => doc.removeEventListener('keydown', onKey)
  }, [selected, doc])

  const move = (id: string, destination: string) => setLibrary(current => {
    const memberships = { ...current.memberships }
    if (destination === 'recent') delete memberships[id]
    else memberships[id] = destination
    return { ...current, memberships }
  })
  const addFolder = (event: FormEvent) => {
    event.preventDefault()
    const value = folderName.trim().slice(0, 48)
    if (!value) return
    if (folders.some(item => item.name.toLowerCase() === value.toLowerCase())) { setError('A library with that name already exists.'); return }
    const item = { id: 'library-' + crypto.randomUUID(), name: value }
    setLibrary(current => ({ ...current, libraries: [...current.libraries, item] }))
    setExpanded(current => ({ ...current, [item.id]: true })); setAdding(false); setFolderName(''); setError('')
    open('library', item.id)
  }
  const deleteFolder = async (item: Library) => {
    if (!await requestConfirmation(doc, 'Delete “' + item.name + '”?', 'Its images will move to Recent.')) return
    setLibrary(current => ({ libraries: current.libraries.filter(x => x.id !== item.id), memberships: Object.fromEntries(Object.entries(current.memberships).filter(([, id]) => id !== item.id)) }))
    if (folder === item.id) open('library')
  }
  const generate = async (event: FormEvent) => {
    event.preventDefault()
    if (busy || !prompt.trim()) return
    setStarting(true); setError('')
    const pending = { label: (name.trim() || prompt.trim()).slice(0, 60) || 'New image', folder }
    setPendingImage(pending)
    try {
      const next = await post<Job>('/api/image-studio/generate', { prompt, name, style, aspect, subject, reference_id: reference || undefined, scene_character_id: sceneCharacter || undefined })
      localStorage.setItem(jobKey, next.id)
      localStorage.setItem(jobLabelKey, pending.label)
      if (folder !== 'recent') localStorage.setItem(jobFolderKey, folder)
      else localStorage.removeItem(jobFolderKey)
      setJob(next); setNow(Date.now())
    } catch (e) { setPendingImage(null); setError(e instanceof Error ? e.message : String(e)) }
    finally { setStarting(false) }
  }
  const cancel = async () => {
    if (!job) return
    try { setJob(await post<Job>('/api/image-studio/jobs/' + job.id + '/cancel')) }
    catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }
  const upload = async (files: FileList | null) => {
    if (!files?.length) return
    setAddingUpload(true); setError('')
    try {
      for (const file of Array.from(files)) {
        const body = new FormData(); body.append('file', file, file.name)
        const result = await api<{ media: ImageItem }>('/api/media/upload', { method: 'POST', body })
        if (folder !== 'recent') move(result.media.id, folder)
      }
      await loadImages()
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
    finally { setAddingUpload(false) }
  }
  const applyReference = (item: ImageItem, next: 'edit' | 'variation') => {
    setReference(item.id); setMode(next); setPrompt(next === 'variation' ? 'Create a variation of the reference image. Preserve its main subject and composition.' : '')
    setSelected(null); setPreview(false); open('new')
  }
  const startNew = (destination = 'recent') => {
    setMode('generate'); setReference(''); setPrompt(''); setName('')
    if (!busy) setJob(null)
    open('new', destination)
  }
  const action = async (item: ImageItem, kind: 'rename' | 'trash' | 'download') => {
    try {
      if (kind === 'download') await downloadMediaFile(doc, '/api/media/' + item.id + '/content', item.filename)
      if (kind === 'rename') {
        const filename = await requestTextInput(doc, 'New filename (keep the file extension):', item.filename)
        if (!filename || filename === item.filename) return
        await post('/api/media/' + item.id + '/rename', { filename })
        setSelected(null); setPreview(false); await loadImages()
      }
      if (kind === 'trash') {
        if (!await requestConfirmation(doc, 'Move “' + item.filename + '” to Temporary Bin?')) return
        await post('/api/media/' + item.id + '/trash')
        setSelected(null); setPreview(false); await loadImages()
      }
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }
  const sendToVideo = (item: ImageItem) => {
    dispatchBridgeEvent(doc, 'tara:open-video-studio', { view: 'new-video', newProject: true, referenceImageId: item.id })
    setSelected(null); setPreview(false)
  }
  const inFolder = (id: string) => images.filter(item => (library.memberships[item.id] || 'recent') === id)
  const moveOptions = (item: ImageItem, destination: string) => <>
    {destination !== 'images' && <button type="button" onClick={e => {
      move(item.id, 'images'); e.currentTarget.closest('details')?.removeAttribute('open')
    }}>Move to Images</button>}
    {destination !== 'recent' && <button type="button" onClick={e => {
      move(item.id, 'recent'); e.currentTarget.closest('details')?.removeAttribute('open')
    }}>Move to Recent</button>}
    <label className="image-menu-move">Move to Library
      <select aria-label={'Move ' + item.filename + ' to library'} value="" disabled={!library.libraries.some(f => f.id !== destination)} onChange={e => {
        if (e.target.value) move(item.id, e.target.value)
        e.currentTarget.closest('details')?.removeAttribute('open')
      }}>
        <option value="">Select library</option>
        {library.libraries.filter(f => f.id !== destination).map(f => <option key={f.id} value={f.id}>{f.name}</option>)}
      </select>
    </label>
  </>
  const sidebarContent = <>
    <nav className="primary-nav video-sidebar-actions" aria-label="Image studio navigation">
      <button type="button" aria-current={view === 'new' ? 'page' : 'false'} onClick={() => busy ? open('new', pendingImage?.folder || 'recent') : startNew()}><span className="nav-icon"><Icon name="new"/></span>New Image{busy && <span className="studio-sidebar-spinner" role="status" aria-label="Image generation in progress"/>}</button>
      <button type="button" aria-current={view === 'library' && folder === 'images' ? 'page' : 'false'} onClick={() => open('library')}><span className="nav-icon"><Icon name="image"/></span>Images</button>
    </nav>
    <section className="video-library-panel" aria-label="Image Library">
      <div className="video-library-heading"><span className="side-label">Image Library</span>
        <button type="button" className="video-library-add-trigger" title="Add library" aria-label="Add image library" onClick={() => { setAdding(true); setError('') }}>+</button>
      </div>
      <div className="video-library-options">{[recent, ...library.libraries].map(item => <div className="video-library-group" key={item.id}>
        <div className="video-library-option">
          <button className="video-library-select" type="button" aria-expanded={Boolean(expanded[item.id])} onClick={() => {
            if (item.id !== 'recent') open('library', item.id)
            else setExpanded(current => ({ ...current, recent: !current.recent }))
          }} onDragOver={event => event.preventDefault()} onDrop={event => { event.preventDefault(); const id = event.dataTransfer.getData('text/tara-image'); if (images.some(x => x.id === id)) { move(id, item.id); if (item.id !== 'recent') open('library', item.id) } }}>
            <Icon name={expanded[item.id] ? 'open' : 'folder'}/><span>{item.name}</span>
            {busy && pendingImage?.folder === item.id && !expanded[item.id] && <span className="studio-sidebar-spinner" role="status" aria-label="Image generation in progress"/>}
          </button>
          <button className="video-library-add-conversation" type="button" title={'New image in ' + item.name} aria-label={'New image in ' + item.name} onClick={() => startNew(item.id)}>+</button>
          {item.id !== 'recent' && <button className="video-library-delete" type="button" aria-label={'Delete ' + item.name} onClick={() => void deleteFolder(item)}>×</button>}
        </div>
        {item.id === 'recent' && expanded[item.id] && <div className="image-sidebar-items">
          {busy && pendingImage?.folder === item.id && <button type="button" className="image-sidebar-pending" onClick={() => open('new', item.id)}>
            <span className="studio-sidebar-spinner" role="status" aria-label="Image generation in progress"/>{pendingImage.label}
          </button>}
          {item.id === 'recent' && inFolder(item.id).map(image => <div className="image-sidebar-row" key={image.id}>
            <button draggable onDragStart={event => event.dataTransfer.setData('text/tara-image', image.id)} type="button" onClick={() => { setSelected(image); setPreview(true) }}>{image.filename}</button>
            <details className="image-sidebar-menu"><summary aria-label={'More actions for ' + image.filename}>⋮</summary><div>{moveOptions(image, 'recent')}</div></details>
          </div>)}
        </div>}
      </div>)}</div>
      {adding && <form className="video-library-add-form" onSubmit={addFolder}><input autoFocus aria-label="New library name" placeholder="Library name" value={folderName} maxLength={48} onChange={e => setFolderName(e.target.value)}/><button type="submit">✓</button><button type="button" onClick={() => setAdding(false)}>×</button></form>}
      {adding && error && <p className="video-library-error" role="alert">{error}</p>}
    </section>
  </>
  return <>
    {createPortal(sidebarContent, sidebar)}
    <div className="image-studio">
      {view === 'new' ? <>
        <header className="image-studio-head"><p className="cat-video-eyebrow">IMAGE STUDIO</p><h1>{mode === 'edit' ? 'Edit Image' : mode === 'variation' ? 'Create Variation' : 'New Image'}</h1><p>Create an image locally from a prompt or reference.</p></header>
        {imageModel && <p role="status">{imageModel.name} · {imageModel.ready ? 'Ready' : `Model files: ${(imageModel.downloaded_bytes / 1e9).toFixed(2)} / ${(imageModel.total_bytes / 1e9).toFixed(2)} GB. Install with scripts/install_character_image_macos.sh if the download is not running.`}</p>}
        <form className="image-studio-form" onSubmit={generate}>
          <label>Image name <input value={name} maxLength={100} placeholder="Optional name" onChange={e => setName(e.target.value)}/></label>
          <label>Prompt <textarea required value={prompt} maxLength={4000} placeholder="Describe the image or the changes to the reference…" onChange={e => setPrompt(e.target.value)}/></label>
          <label>Saved character <select value={sceneCharacter} onChange={e => {
            const id = e.target.value
            setSceneCharacter(id)
            const selected = characters.find(c => c.id === id)
            if (selected) { setStyle(characterVisualStyle(selected)); setSubject('scene'); setReference('') }
          }}><option value="">None</option>{characters.map(c => <option key={c.id} value={c.id}>{c.name} · {characterVisualStyle(c)}</option>)}</select></label>
          <div className="image-studio-options"><label>Style <select value={style} disabled={!!sceneCharacter} onChange={e => setStyle(e.target.value)}><option value="cartoon">Cartoon</option><option value="cinematic">Cinematic</option><option value="realistic">Realistic</option><option value="comic">Comic</option></select></label>
          <label>Image type <select value={subject} onChange={e => setSubject(e.target.value)}><option value="scene">Scene or image</option><option value="character">Character · transparent PNG</option><option value="prop">Prop or tool · transparent PNG</option></select></label>
          <label>Aspect ratio <select value={subject === 'scene' ? aspect : '9:16'} disabled={subject !== 'scene'} onChange={e => setAspect(e.target.value)}><option>1:1</option><option>16:9</option><option>9:16</option></select></label></div>
          <label>Reference image <select value={reference} onChange={e => setReference(e.target.value)}><option value="">None</option>{images.map(item => <option key={item.id} value={item.id}>{item.filename}</option>)}</select></label>
          <button className="cat-video-primary" type="submit" disabled={busy || !prompt.trim()}>{busy ? 'Generating…' : 'Generate image'}</button>
          {busy && <div className="image-studio-progress" role="status"><progress/><span>{job?.status === 'cancelling' ? 'Cancelling…' : job?.status === 'queued' ? 'Waiting for local resources…' : 'Generating locally…'} {job ? Math.max(0, Math.floor(now / 1000 - job.started_at)) + 's' : ''}</span><button type="button" onClick={() => void cancel()} disabled={!job || job.status === 'cancelling'}>Cancel</button></div>}
          {job && <ImageGenerationPipeline job={job} />}
          {job?.status === 'complete' && job.media && <div className="image-studio-result"><ImageTile item={job.media} onOpen={() => { setSelected(job.media!); setPreview(true) }}/><button type="button" onClick={() => { move(job.media!.id, 'images'); open('library') }}>View in Images</button></div>}
          {job?.status === 'cancelled' && <p role="status">Image generation cancelled.</p>}
        </form>
      </> : <>
        <header className="image-studio-head"><p className="cat-video-eyebrow">IMAGE LIBRARY</p><h1>{currentFolder.name}</h1><p>Uploaded and generated images in this library.</p></header>
        <input ref={uploadInput} type="file" accept="image/png,image/jpeg,image/webp,image/gif,image/bmp,image/tiff" multiple disabled={addingUpload} hidden onChange={e => { void upload(e.target.files); e.target.value = '' }}/>
        <div className="studio-gallery-groups">
          {(['uploaded', 'generated'] as const).map(source => {
            const items = inFolder(currentFolder.id).filter(item => item.source === source)
            return <section className="studio-gallery-group" key={source}>
              <h3>{source === 'uploaded' ? 'Uploaded' : 'Generated'}</h3>
              <div className="studio-gallery-grid">
                {source === 'uploaded' && <button type="button" className="studio-upload-tile" disabled={addingUpload} aria-label="Upload images" onClick={() => uploadInput.current?.click()}><span>+</span><small>{addingUpload ? 'Uploading…' : 'Upload'}</small></button>}
                {items.map(item => <MediaCard key={item.id} item={{ ...item, kind: 'image' }} smartFrame
                    onDragStart={e => e.dataTransfer.setData('text/tara-image', item.id)}
                    onOpen={() => { setSelected(item); setPreview(true) }}
                    onAction={name => { if (name === 'rename' || name === 'trash') void action(item, name) }}
                    extraMenu={<>
                      {item.source === 'generated' && <button type="button" onClick={async e => {
                        e.currentTarget.closest('details')?.removeAttribute('open')
                        try {
                          await post('/api/storyboard', { action: 'media_cutout', id: item.id, name: item.filename.replace(/\.[^.]+$/, '') })
                          await loadImages()
                        } catch (err) { setError(err instanceof Error ? err.message : String(err)) }
                      }}>Create transparent PNG</button>}
                      <button type="button" onClick={e => { e.currentTarget.closest('details')?.removeAttribute('open'); applyReference(item, 'edit') }}>Edit Image</button>
                      <button type="button" onClick={e => { e.currentTarget.closest('details')?.removeAttribute('open'); applyReference(item, 'variation') }}>Create Variation</button>
                      <button type="button" onClick={e => { e.currentTarget.closest('details')?.removeAttribute('open'); sendToVideo(item) }}>Use in Video</button>
                      {moveOptions(item, currentFolder.id)}
                    </>}/>)}
              </div>
            </section>
          })}
          {currentFolder.id === 'images' && <StoryboardImageGallery />}
        </div>
      </>}
      {error && <p className="video-library-error" role="alert">{error}</p>}
    </div>
    {selected && createPortal(<div className="image-studio-overlay" role="dialog" aria-modal="true" aria-label={selected.filename} onClick={() => { setSelected(null); setPreview(false) }}>
      <div className="image-studio-dialog" onClick={e => e.stopPropagation()}>
        <button type="button" className="image-studio-close" onClick={() => { setSelected(null); setPreview(false) }}>Close</button>
        <h2>{selected.filename}</h2>
        {preview && <FullImage item={selected}/>}
        <div className="image-studio-actions">
          <button type="button" onClick={() => applyReference(selected, 'edit')}>Edit Image</button>
          <button type="button" onClick={() => applyReference(selected, 'variation')}>Create Variation</button>
          <button type="button" onClick={() => sendToVideo(selected)}>Use in Video</button>
          <button type="button" onClick={() => void action(selected, 'rename')}>Rename</button>
          <button type="button" onClick={() => void action(selected, 'download')}>Download</button>
          <button type="button" onClick={() => void action(selected, 'trash')}>Move to Bin</button>
        </div>
        {error && <p role="alert">{error}</p>}
      </div>
    </div>, doc.body)}
  </>
}
function ImageTile({ item, onOpen }: { item: ImageItem; onOpen: () => void }) {
  const ratio = !item.width || !item.height ? '1 / 1' : item.width === item.height ? '1 / 1' : item.height > item.width ? '9 / 16' : '16 / 9'
  return <button type="button" className="image-studio-tile" style={{ '--media-ratio': ratio } as CSSProperties} onClick={onOpen} aria-label={'Open ' + item.filename}><MediaThumbnail id={item.id} kind="image" alt={item.filename}/></button>
}
function FullImage({ item }: { item: ImageItem }) {
  const url = useMediaObjectUrl('/api/media/' + item.id + '/content')
  return url ? <img className="image-studio-full" src={url} alt={item.filename}/> : null
}
