import { useEffect, useRef, useState, type ChangeEvent } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type Character = { id: string; name: string; video_specs?: Record<string, string | number> }

function applyCharacterSpecs(event: ChangeEvent<HTMLSelectElement>) {
  const doc = event.currentTarget.ownerDocument
  const selected = Array.from(event.currentTarget.selectedOptions)
  if (selected.length !== 1) return
  let specs: { aspect_ratio?: string; frame_rate?: string | number; resolution?: string } = {}
  try { specs = JSON.parse(selected[0].dataset.videoSpecs || '{}') } catch { return }
  const fields: Array<[string, string | undefined]> = [
    ['videoAspect', specs.aspect_ratio || '16:9'], ['videoFps', String(specs.frame_rate || 24)], ['videoResolution', specs.resolution || '320p'],
  ]
  for (const [id, value] of fields) {
    const field = doc.getElementById(id)
    if (!value) continue
    if (field instanceof doc.defaultView!.HTMLInputElement || field instanceof doc.defaultView!.HTMLSelectElement) field.value = value
  }
}

export default function VideoCharacterChoices({ mount }: { mount: HTMLElement }) {
  const [characters, setCharacters] = useState<Character[]>([])
  const selectedIds = useRef<string[]>([])
  const applySelection = () => {
    const select = mount.querySelector<HTMLSelectElement>('#videoCharacterChoices')
    if (select) for (const option of Array.from(select.options)) option.selected = selectedIds.current.includes(option.value)
  }
  useEffect(() => { applySelection() }, [characters])
  useEffect(() => {
    const doc = mount.ownerDocument
    const load = async () => {
      try {
        const response = await fetch('/api/video/characters', { cache: 'no-store' })
        const result = await response.json()
        if (!response.ok) throw new Error(result.error || 'Could not load character configurations.')
        const next = Array.isArray(result.characters) ? result.characters as Character[] : []
        const select = mount.querySelector<HTMLSelectElement>('#videoCharacterChoices')
        if (select) selectedIds.current = Array.from(select.selectedOptions, option => option.value)
        setCharacters(next)
        dispatchBridgeEvent(doc, 'tara:video-character-data', { characters: next })
      } catch (error) {
        setCharacters([])
        dispatchBridgeEvent(doc, 'tara:video-character-data', { characters: [] })
        dispatchBridgeEvent(doc.getElementById('toast') || doc, 'tara:toast-show', { message: error instanceof Error ? error.message : 'Could not load character configurations.' })
      }
    }
    const onOpen = (event: Event) => {
      const detail = (event as CustomEvent<{ view?: string; section?: string }>).detail
      if (detail?.view === 'project' || detail?.view === 'library' && detail.section === 'characters') void load()
    }
    const onRefresh = () => void load()
    doc.addEventListener('tara:open-video-studio', onOpen)
    doc.addEventListener('tara:video-character-list-refresh-request', onRefresh)
    return () => {
      doc.removeEventListener('tara:open-video-studio', onOpen)
      doc.removeEventListener('tara:video-character-list-refresh-request', onRefresh)
    }
  }, [mount])
  return <>
    Use configured characters (optional)
    <select id="videoCharacterChoices" multiple size={4} aria-describedby="videoCharacterChoiceHint" onChange={(event) => {
      selectedIds.current = Array.from(event.currentTarget.selectedOptions, option => option.value)
      applyCharacterSpecs(event)
    }}>
      {characters.map(character => <option key={character.id} value={character.id} data-video-specs={JSON.stringify(character.video_specs || {})}>{character.name}</option>)}
      {!characters.length && <option disabled value="">No saved configurations; Tara will invent a consistent cast.</option>}
    </select>
    <small id="videoCharacterChoiceHint">Choose saved character configurations. If none are selected, Tara will create a character bible and keep those designs consistent throughout the plan.</small>
  </>
}
