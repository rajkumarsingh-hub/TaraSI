import { useEffect, useRef, useState, type FormEvent } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type Character = {
  id: string; name: string; description: string; dialogue_style?: string; voice_name?: string
  voice_description?: string; image_guidance?: string; video_specs?: Record<string, string>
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
  if (!character) return null
  const moveToBin = async () => {
    if (busy) return
    setBusy(true)
    setFeedback('Moving character to the Temporary Bin…')
    try {
      const response = await fetch('/api/video/characters/trash', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: character.id }) })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Character was not removed.')
      setCharacter(null)
      setCharacterScreen(mount.ownerDocument, 'gallery')
      dispatchBridgeEvent(mount.ownerDocument, 'tara:video-character-list-refresh-request')
    } catch (error) {
      setFeedback(`Character was not removed. ${error instanceof Error ? error.message : String(error)}`)
    } finally { setBusy(false) }
  }
  const download = () => {
    const blob = new Blob([JSON.stringify(character, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const link = mount.ownerDocument.createElement('a')
    link.href = url
    link.download = `${String(character.name || 'character').replace(/[^a-z0-9_-]+/gi, '_')}.json`
    link.click()
    mount.ownerDocument.defaultView?.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  const specs = character.video_specs || {}
  const fields: [string, string | undefined][] = [
    ['Visual identity', character.description], ['Dialogue style', character.dialogue_style],
    ['Character voice', character.voice_name], ['Voice direction', character.voice_description],
    ['Image-generation guidance', character.image_guidance], ['Aspect ratio', specs.aspect_ratio || '16:9'],
    ['Frame rate', `${specs.frame_rate || '24'} fps`], ['Resolution', specs.resolution || '320p'], ['Video style', specs.style],
  ]
  const optional = new Set(['Dialogue style', 'Character voice', 'Voice direction', 'Image-generation guidance', 'Video style'])
  return <>
    <button type="button" className="studio-character-back" onClick={() => setCharacterScreen(mount.ownerDocument, 'gallery')}>← Characters</button>
    <h2 className="video-section-title">{character.name}</h2>
    <dl className="studio-character-details">{fields.filter(([label, value]) => value || !optional.has(label)).flatMap(([label, value]) => [
      <dt key={`term-${label}`}>{label}</dt>, <dd key={`value-${label}`}>{value || ''}</dd>,
    ])}</dl>
    <div className="studio-character-actions">
      <button type="button" className="video-secondary" onClick={() => {
        mount.ownerDocument.getElementById('videoCharacterEditorMount')?.dispatchEvent(new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)('tara:video-character-editor-setup', { detail: { character } }))
        setCharacterScreen(mount.ownerDocument, 'form')
      }}>Edit / rename</button>
      <button type="button" className="video-secondary" onClick={download}>Download JSON</button>
      <button type="button" className="video-secondary" disabled={busy} onClick={() => void moveToBin()}>{busy ? 'Moving…' : 'Move to Temporary Bin'}</button>
    </div>
    <div className="video-feedback" role="status" aria-live="polite">{feedback}</div>
  </>
}

type CharacterFields = {
  name: string; description: string; dialogue_style: string; voice_name: string; voice_description: string
  image_guidance: string; aspect_ratio: string; frame_rate: string; resolution: string; style: string
}
const emptyFields: CharacterFields = { name: '', description: '', dialogue_style: '', voice_name: '', voice_description: '', image_guidance: '', aspect_ratio: '16:9', frame_rate: '24', resolution: '320p', style: '' }

function fieldsFor(character?: Character): CharacterFields {
  const specs = character?.video_specs || {}
  return {
    name: character?.name || '', description: character?.description || '', dialogue_style: character?.dialogue_style || '',
    voice_name: character?.voice_name || '', voice_description: character?.voice_description || '', image_guidance: character?.image_guidance || '',
    aspect_ratio: specs.aspect_ratio || '16:9', frame_rate: specs.frame_rate || '24', resolution: specs.resolution || '320p', style: specs.style || '',
  }
}

export function VideoCharacterEditor({ mount }: { mount: HTMLElement }) {
  const [character, setCharacter] = useState<Character | null>(null)
  const [fields, setFields] = useState(emptyFields)
  const [feedback, setFeedback] = useState('')
  const [saving, setSaving] = useState(false)
  const nameInput = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const setup = (event: Event) => {
      const value = (event as CustomEvent<{ character?: Character }>).detail?.character || null
      setCharacter(value)
      setFields(fieldsFor(value || undefined))
      setFeedback('')
      setSaving(false)
      requestAnimationFrame(() => nameInput.current?.focus())
    }
    mount.addEventListener('tara:video-character-editor-setup', setup)
    return () => {
      mount.removeEventListener('tara:video-character-editor-setup', setup)
    }
  }, [mount])

  const update = (key: keyof CharacterFields, value: string) => setFields((previous) => ({ ...previous, [key]: value }))
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (saving) return
    setSaving(true)
    setFeedback('Saving character configuration…')
    try {
      const response = await fetch('/api/video/characters', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          id: character?.id || '', name: fields.name, description: fields.description,
          dialogue_style: fields.dialogue_style, voice_name: fields.voice_name,
          voice_description: fields.voice_description, image_guidance: fields.image_guidance,
          video_specs: { aspect_ratio: fields.aspect_ratio, frame_rate: fields.frame_rate, resolution: fields.resolution, style: fields.style },
        }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Character was not saved.')
      setSaving(false)
      const saved = result.character || { ...fields, id: character?.id || result?.character?.id || '', video_specs: { aspect_ratio: fields.aspect_ratio, frame_rate: fields.frame_rate, resolution: fields.resolution, style: fields.style } }
      setCharacterScreen(mount.ownerDocument, 'details')
      mount.ownerDocument.getElementById('videoCharacterDetailsMount')?.dispatchEvent(new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)('tara:video-character-display', { detail: { character: saved } }))
      dispatchBridgeEvent(mount.ownerDocument, 'tara:video-character-list-refresh-request')
      setFeedback(character ? 'Character configuration updated.' : 'Character configuration saved.')
    } catch (error) {
      setSaving(false)
      setFeedback(`Character was not saved. ${error instanceof Error ? error.message : String(error)}`)
    }
  }

  return <>
    <button type="button" className="studio-character-back" onClick={() => {
      if (character) {
        mount.ownerDocument.getElementById('videoCharacterDetailsMount')?.dispatchEvent(new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)('tara:video-character-display', { detail: { character } }))
        setCharacterScreen(mount.ownerDocument, 'details')
      } else setCharacterScreen(mount.ownerDocument, 'gallery')
    }}>← Cancel</button>
    <h2 className="video-section-title">{character ? `Edit ${character.name}` : 'Add Character'}</h2>
    <form className="video-form" id="videoCharacterForm" onSubmit={submit}>
      <label>Character name<input ref={nameInput} maxLength={80} required placeholder="Mina" value={fields.name} onChange={(event) => update('name', event.target.value)} /></label>
      <label>Dialogue style<input maxLength={250} placeholder="Warm, curious, short sentences" value={fields.dialogue_style} onChange={(event) => update('dialogue_style', event.target.value)} /></label>
      <label className="wide">Visual identity<textarea maxLength={1500} required placeholder="Age, face, hair, clothing, build, colors, and distinctive features. Keep this description stable." value={fields.description} onChange={(event) => update('description', event.target.value)} /></label>
      <label>Character voice<input maxLength={120} placeholder="Voice name or preset" value={fields.voice_name} onChange={(event) => update('voice_name', event.target.value)} /></label>
      <label>Voice direction<input maxLength={500} placeholder="Tone, accent, pace, and vocal texture" value={fields.voice_description} onChange={(event) => update('voice_description', event.target.value)} /></label>
      <label className="wide">Image-generation guidance<textarea maxLength={1000} placeholder="Preferred camera, lighting, framing, and visual details for this character" value={fields.image_guidance} onChange={(event) => update('image_guidance', event.target.value)} /></label>
      <div className="character-spec-group"><strong>Video specifications</strong>
        <label>Aspect ratio<select value={fields.aspect_ratio} onChange={(event) => update('aspect_ratio', event.target.value)}><option value="16:9">16:9 landscape</option><option value="9:16">9:16 portrait</option></select></label>
        <label>Frame rate<select value={fields.frame_rate} onChange={(event) => update('frame_rate', event.target.value)}>{['24','30','25','60','50','15','12'].map((item) => <option key={item}>{item}</option>)}</select></label>
        <label>Resolution<select value={fields.resolution} onChange={(event) => update('resolution', event.target.value)}>{['320p','448p','576p'].map((item) => <option key={item}>{item}</option>)}</select></label>
        <label>Video style<input maxLength={300} placeholder="Cinematic natural light, restrained camera movement" value={fields.style} onChange={(event) => update('style', event.target.value)} /></label>
      </div>
      <div className="wide"><button className="memory-close" type="submit" disabled={saving}>{saving ? 'Saving…' : character ? 'Update character configuration' : 'Save character configuration'}</button></div>
      <div className="video-feedback" role="status" aria-live="polite">{feedback}</div>
    </form>
  </>
}
