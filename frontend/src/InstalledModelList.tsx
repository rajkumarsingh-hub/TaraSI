import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'
import { hasNativeRequestBroker, requestConfirmation } from './confirmRequest'

type Model = { name: string; status: string; disabled: boolean; title: string }
type Props = { mount: HTMLElement; initialModels: Model[] }

export default function InstalledModelList({ mount, initialModels }: Props) {
  const [models, setModels] = useState(initialModels)
  const [pending, setPending] = useState('')

  useEffect(() => {
    const sync = (event: Event) => {
      const next = (event as CustomEvent<{ models: Model[] }>).detail?.models
      if (Array.isArray(next)) {
        setModels(next)
        setPending('')
      }
    }
    mount.addEventListener('tara:installed-model-state', sync)
    return () => {
      mount.removeEventListener('tara:installed-model-state', sync)
    }
  }, [mount])

  const remove = async (name: string) => {
    if (!hasNativeRequestBroker(mount.ownerDocument)
      && !await requestConfirmation(mount.ownerDocument, `Remove ${name} and delete its local model files from Ollama? This cannot be undone.`)) return
    setPending(name)
    try {
      const response = await fetch('/api/models/uninstall', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ model_name: name }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || `Could not remove ${name}.`)
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: `${result.model_name || name} removal started.` })
      dispatchBridgeEvent(mount.ownerDocument, 'tara:settings-refresh-request')
    } catch (error) {
      const message = error instanceof Error ? error.message : `Could not remove ${name}.`
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message })
      setPending('')
    }
  }

  return models.length ? <>
    {models.map((model) => <div className="installed-chat-model" key={model.name}>
      <div><strong>{model.name}</strong><small>{model.status}</small></div>
      <button type="button" className="memory-close" disabled={model.disabled || Boolean(pending)} title={model.title} onClick={() => void remove(model.name)}>
        {pending === model.name ? 'Removing…' : 'Remove'}
      </button>
    </div>)}
  </> : <p className="catalog-footnote">No local chat models found in Ollama yet.</p>
}
