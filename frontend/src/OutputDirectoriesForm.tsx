import { useEffect, useRef, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type Directories = { images: string; videos: string; audio: string; text: string; word: string; excel: string }
type FormState = { directories: Directories; imageGenerationUrl: string }
const emptyDirectories: Directories = { images: '', videos: '', audio: '', text: '', word: '', excel: '' }
const directoryFields: { key: keyof Directories; id: string; label: string; placeholder: string }[] = [
  { key: 'images', id: 'outputImages', label: 'Images', placeholder: '/path/to/images' },
  { key: 'videos', id: 'outputVideos', label: 'Videos', placeholder: '/path/to/videos' },
  { key: 'audio', id: 'outputAudio', label: 'Audio', placeholder: '/path/to/audio' },
  { key: 'text', id: 'outputText', label: 'Text', placeholder: '/path/to/text' },
  { key: 'word', id: 'outputWord', label: 'Word documents', placeholder: '/path/to/word' },
  { key: 'excel', id: 'outputExcel', label: 'Excel workbooks', placeholder: '/path/to/excel' },
]

export default function OutputDirectoriesForm({ mount }: { mount: HTMLFormElement }) {
  const [state, setState] = useState<FormState>({ directories: emptyDirectories, imageGenerationUrl: 'http://127.0.0.1:7860' })
  const [saving, setSaving] = useState(false)
  const savingRef = useRef(false)

  useEffect(() => {
    const sync = (value: Partial<FormState>) => setState((current) => ({
      directories: { ...current.directories, ...value.directories },
      imageGenerationUrl: value.imageGenerationUrl || current.imageGenerationUrl,
    }))
    const onState = (event: Event) => sync((event as CustomEvent<Partial<FormState>>).detail || {})
    mount.addEventListener('tara:output-directories-state', onState)
    fetch('/api/settings', { cache: 'no-store' }).then(async (response) => {
      const data = await response.json()
      if (response.ok) sync({ directories: data.output_directories || {}, imageGenerationUrl: data.image_generation_url })
    }).catch(() => {})

    const notify = (message: string) => dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message })
    const onSubmit = (event: Event) => {
      event.preventDefault()
      const directories = Object.fromEntries(directoryFields.map((field) => [field.key, mount.querySelector<HTMLInputElement>(`#${field.id}`)?.value.trim() || ''])) as Directories
      const imageGenerationUrl = mount.querySelector<HTMLInputElement>('#imageGenerationUrl')?.value.trim() || ''
      void (async () => {
        if (savingRef.current) return
        savingRef.current = true
        setSaving(true)
        try {
          const response = await fetch('/api/settings/output-directories', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ directories, image_generation_url: imageGenerationUrl }),
          })
          const result = await response.json()
          if (!response.ok) throw new Error(result.error || 'Could not save file locations.')
          setState({ directories: { ...emptyDirectories, ...(result.output_directories || directories) }, imageGenerationUrl: result.image_generation_url || imageGenerationUrl })
          notify('File save locations updated.')
        } catch (error) {
          notify(error instanceof Error ? error.message : 'Could not save file locations.')
        } finally {
          savingRef.current = false
          setSaving(false)
        }
      })()
    }
    mount.addEventListener('submit', onSubmit)
    return () => {
      mount.removeEventListener('tara:output-directories-state', onState)
      mount.removeEventListener('submit', onSubmit)
    }
  }, [mount])

  const updateDirectory = (key: keyof Directories, value: string) => setState((current) => ({ ...current, directories: { ...current.directories, [key]: value } }))

  return <>
    <div className="output-directory-grid">
      {directoryFields.map((field) => <label key={field.key} htmlFor={field.id}>{field.label}<input id={field.id} type="text" placeholder={field.placeholder} value={state.directories[field.key]} disabled={saving} onChange={(event) => updateDirectory(field.key, event.currentTarget.value)} /></label>)}
    </div>
    <label htmlFor="imageGenerationUrl">Local raster image backend<input id="imageGenerationUrl" type="url" placeholder="http://127.0.0.1:7860" value={state.imageGenerationUrl} disabled={saving} onChange={(event) => setState((current) => ({ ...current, imageGenerationUrl: event.currentTarget.value }))} /></label>
    <p className="settings-note">Tara uses its local LTX-2.5 model when available. This local Stable Diffusion WebUI API address is the cross-platform fallback. It must use localhost, 127.0.0.1, or ::1.</p>
    <button className="memory-close" type="submit" style={{ marginTop: 12 }} disabled={saving}>{saving ? 'Saving…' : 'Save locations'}</button>
  </>
}
