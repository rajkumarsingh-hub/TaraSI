import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'
import ModelLicences from './ModelLicences'
import { licenceBadge, monetisedOutputWarning, type LicenceEntry } from './modelLicenceData'

type Model = { id: string; name: string; provider: string; licence?: LicenceEntry }
type Capability = {
  id: string
  name: string
  description: string
  selected: string
  compatible_models: Model[]
  status: string
  hint: string
  installed_model: string
}
type Props = { mount: HTMLElement; initialCapabilities: Capability[] }

export default function ModelCapabilitySettings({ mount, initialCapabilities }: Props) {
  const [capabilities, setCapabilities] = useState(initialCapabilities)
  const [saving, setSaving] = useState('')

  useEffect(() => {
    const sync = (event: Event) => {
      const next = (event as CustomEvent<{ capabilities: Capability[] }>).detail?.capabilities
      if (Array.isArray(next)) setCapabilities(next)
    }
    mount.addEventListener('tara:model-capability-state', sync)
    return () => {
      mount.removeEventListener('tara:model-capability-state', sync)
    }
  }, [mount])

  const request = async (capability: Capability, value: string) => {
    setSaving(capability.id)
    const feedback = (text: string) => dispatchBridgeEvent(mount.ownerDocument.getElementById('modelCapabilityFeedback') || mount, 'tara:model-status-text', { text })
    feedback(`Saving ${capability.name} model…`)
    try {
      const response = await fetch('/api/settings/model-capabilities', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ assignments: { [capability.id]: value } }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not save the model assignment.')
      const settingsResponse = await fetch('/api/settings', { cache: 'no-store' })
      const settings = await settingsResponse.json()
      if (!settingsResponse.ok) throw new Error(settings.error || 'The assignment was saved, but the model catalog could not be refreshed.')
      const next = { capabilities: settings.ai_model_capabilities?.capabilities || [] }
      mount.dataset.modelCapabilityState = JSON.stringify(next)
      dispatchBridgeEvent(mount, 'tara:model-capability-state', next)
      feedback(`${capability.name} model saved.`)
    } catch (error) {
      feedback(`Model assignment was not saved. ${error instanceof Error ? error.message : 'Try again.'}`)
    } finally {
      setSaving('')
    }
  }

  return <>
    {capabilities.map((capability) => {
      const choices = capability.compatible_models || []
      return <div className="model-capability-row" role="group" aria-label={capability.name} key={capability.id}>
        <div><strong>{capability.name}</strong><small>{capability.description}</small></div>
        <div>
          <select aria-label={`Model for ${capability.name}`} value={capability.selected || ''} disabled={!choices.length || saving === capability.id} onChange={(event) => void request(capability, event.currentTarget.value)}>
            {!choices.length
              ? <option value="">No compatible model installed</option>
              : <>
                <option value="">Select a model</option>
                {choices.map((model) => <option value={model.id} key={model.id}>{model.name} · {model.provider}</option>)}
              </>}
          </select>
          <div className="model-capability-hint">{capability.status === 'available' ? `Selected: ${capability.installed_model || 'Choose a model'}` : capability.hint}</div>
          {(() => {
            const selected = choices.find((model) => model.id === capability.selected)
            if (!selected?.licence) return null
            const warning = monetisedOutputWarning(selected.licence)
            return <div className="model-capability-hint">
              Licence: {licenceBadge(selected.licence)} · {selected.licence.licence_name}
              {warning ? <div role="note">{warning}</div> : null}
            </div>
          })()}
        </div>
      </div>
    })}
    <ModelLicences />
  </>
}
