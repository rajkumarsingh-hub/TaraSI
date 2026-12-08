import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

export default function VideoDestination({ mount }: { mount: HTMLElement }) {
  const [text, setText] = useState(mount.dataset.destinationText || mount.textContent || '')

  useEffect(() => {
    const update = (event: Event) => {
      const next = (event as CustomEvent<{ text?: string }>).detail?.text
      if (typeof next === 'string') setText(next)
    }
    mount.addEventListener('tara:video-destination-state', update)
    setText(mount.dataset.destinationText || mount.textContent || '')
    return () => mount.removeEventListener('tara:video-destination-state', update)
  }, [mount])

  useEffect(() => {
    const loadSettings = async () => {
      try {
        const response = await fetch('/api/settings', { cache: 'no-store' })
        const settings = await response.json()
        if (!response.ok) throw new Error(settings.error || 'Could not load Tara settings.')
        const output = settings.output_directories?.videos || 'No video export folder is configured in Settings → Save locations.'
        const text = `Final exports destination: ${output}`
        mount.dataset.destinationText = text
        setText(text)
        dispatchBridgeEvent(mount, 'tara:video-destination-state', { text })
        dispatchBridgeEvent(mount.ownerDocument.getElementById('videoSetupContentMount') || mount, 'tara:video-local-settings-state', {
          working_directory: settings.video_working_directory || '',
          ltx_model_path: settings.ltx_model_path || '',
          ltx_terms_acknowledged: Boolean(settings.ltx_terms_acknowledged),
        })
      } catch (error) {
        dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: error instanceof Error ? error.message : 'Could not load Tara settings.' })
      }
    }
    const onOpen = (event: Event) => {
      const view = (event as CustomEvent<{ view?: string }>).detail?.view
      if (view !== 'library') void loadSettings()
    }
    const onRefresh = () => void loadSettings()
    mount.ownerDocument.addEventListener('tara:open-video-studio', onOpen)
    mount.ownerDocument.addEventListener('tara:video-settings-refresh-request', onRefresh)
    return () => {
      mount.ownerDocument.removeEventListener('tara:open-video-studio', onOpen)
      mount.ownerDocument.removeEventListener('tara:video-settings-refresh-request', onRefresh)
    }
  }, [mount])

  return <>{text}</>
}
