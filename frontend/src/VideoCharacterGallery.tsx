import { useEffect, useState, type MouseEvent } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'
import { useDismissibleStudioMenus } from './useDismissibleStudioMenus'
import MediaThumbnail from './MediaThumbnail'
import CharacterVisualStylePicker, { characterVisualStyle, type CharacterVisualStyle } from './CharacterVisualStylePicker'

type Character = { id: string; name: string; description: string; storyboard_style?: string; character_image_id?: string; video_specs?: Record<string, string>; [key: string]: unknown }

function readCharacters(mount: HTMLElement): Character[] {
  try { const parsed = JSON.parse(mount.dataset.characters || '[]'); return Array.isArray(parsed) ? parsed : [] } catch { return [] }
}

export default function VideoCharacterGallery({ mount }: { mount: HTMLElement }) {
  useDismissibleStudioMenus(mount)
  const [characters, setCharacters] = useState(() => readCharacters(mount))
  const [style, setStyle] = useState<CharacterVisualStyle>('cinematic')
  const [pending, setPending] = useState('')
  useEffect(() => {
    const update = (event: Event) => {
      const next = (event as CustomEvent<{ characters?: Character[] }>).detail?.characters
      if (Array.isArray(next)) setCharacters(next)
    }
    const updateStyle = (event: Event) => setStyle((event as CustomEvent<{ style: CharacterVisualStyle }>).detail.style)
    mount.addEventListener('tara:character-gallery-style', updateStyle)
    mount.addEventListener('tara:video-character-gallery-update', update)
    mount.ownerDocument.addEventListener('tara:video-character-data', update)
    return () => {
      mount.removeEventListener('tara:character-gallery-style', updateStyle)
      mount.removeEventListener('tara:video-character-gallery-update', update)
      mount.ownerDocument.removeEventListener('tara:video-character-data', update)
    }
  }, [mount])

  const request = async (action: string, character?: Character, button?: HTMLButtonElement) => {
    if (action === 'download' && character) {
      const blob = new Blob([JSON.stringify(character, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const link = mount.ownerDocument.createElement('a')
      link.href = url
      link.download = `${String(character.name || 'character').replace(/[^a-z0-9_-]+/gi, '_')}.json`
      link.click()
      mount.ownerDocument.defaultView?.setTimeout(() => URL.revokeObjectURL(url), 1000)
      return
    }
    if (action === 'trash' && character) {
      if (pending) return
      setPending(character.id)
      if (button) button.disabled = true
      try {
        const response = await fetch('/api/video/characters/trash', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: character.id }) })
        const result = await response.json()
        if (!response.ok) throw new Error(result.error || 'Character was not moved.')
        setCharacters(current => current.filter(item => item.id !== character.id))
        dispatchBridgeEvent(mount.ownerDocument, 'tara:video-character-list-refresh-request')
        dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: `${character.name} moved to the Bin.` })
      } catch (error) {
        dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: `Character was not moved. ${error instanceof Error ? error.message : String(error)}` })
        if (button) button.disabled = false
      } finally { setPending('') }
      return
    }
    const doc = mount.ownerDocument
    const details = doc.getElementById('videoCharacterDetailsMount')
    const editor = doc.getElementById('videoCharacterEditorMount')
    const setScreen = (screen: 'gallery' | 'details' | 'form') => {
      const panels: Record<string, string> = { gallery: 'studioCharactersContent', details: 'videoCharacterDetailsContent', form: 'videoCharacterFormContent' }
      for (const [name, id] of Object.entries(panels)) { const panel = doc.getElementById(id); if (panel) panel.hidden = name !== screen }
    }
    if (action === 'add' || action === 'rename') {
      editor?.dispatchEvent(new (doc.defaultView?.CustomEvent || CustomEvent)('tara:video-character-editor-setup', { detail: { character: character || null, style } }))
      setScreen('form')
      return
    }
    if (action === 'view' && character) {
      details?.dispatchEvent(new (doc.defaultView?.CustomEvent || CustomEvent)('tara:video-character-display', { detail: { character } }))
      setScreen('details')
      return
    }
  }
  const stop = (event: MouseEvent) => event.stopPropagation()

  return <>
    <div className="character-gallery-style-picker"><strong>Visual style</strong><CharacterVisualStylePicker value={style} onChange={setStyle} /></div>
    <button type="button" className="studio-upload-tile" aria-label="Add a character" onClick={() => request('add')}>
      <span>+</span><small>Add Character</small>
    </button>
    {characters.filter(character => characterVisualStyle(character) === style).map((character) => {
      const previewId = character.character_image_id || ''
      return <div className="studio-character-card-wrap studio-character-portrait" key={character.id}>
      <button type="button" className={`studio-character-card ${previewId ? 'has-preview' : ''}`} aria-label={`View ${character.name} character details`} onClick={() => request('view', character)}>
        {previewId && <MediaThumbnail className="studio-character-thumbnail" id={previewId}
          kind="image" alt={`${character.name} generated portrait`} />}
        <span className="studio-character-card-caption"><strong>{character.name}</strong><small>{character.description}</small></span>
      </button>
      <details className="studio-card-menu" onClick={stop}>
        <summary title="More actions" aria-label={`More actions for ${character.name}`}>⋮</summary>
        <div className="studio-media-actions">
          <button type="button" onClick={(event) => { event.currentTarget.closest('details')!.open = false; request('rename', character) }}>Edit Configuration</button>
          <button type="button" onClick={(event) => { event.currentTarget.closest('details')!.open = false; request('download', character) }}>Download</button>
          <button type="button" disabled={pending === character.id} onClick={(event) => { event.currentTarget.closest('details')!.open = false; void request('trash', character, event.currentTarget) }}>Move to Bin</button>
        </div>
      </details>
    </div>
    })}
  </>
}
