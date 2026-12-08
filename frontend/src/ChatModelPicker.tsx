import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type ChatModel = {
  id: string
  name: string
  capabilities?: string[]
}

type ModelCatalog = {
  capabilities?: Array<{
    id: string
    selected?: string
    compatible_models?: ChatModel[]
  }>
}

type ModelOption = { id: string; label: string }

type PickerUpdate = { catalog: ModelCatalog; activeModel: string }

type Props = {
  select: HTMLSelectElement
  initialModels: ModelOption[]
  initialSelected: string
}

function optionsFromCatalog({ catalog, activeModel }: PickerUpdate) {
  const capability = catalog.capabilities?.find((item) => item.id === 'text_generation')
  const models = capability?.compatible_models ?? []
  const options = models.map((model) => ({
    id: model.id,
    label: `${model.name}${model.capabilities?.includes('video_quality_review') ? ' · Vision' : ''}`,
  }))
  const selected = models.find((model) => model.name === activeModel)?.id
    || capability?.selected
    || options[0]?.id
    || ''
  return { options, selected }
}

export default function ChatModelPicker({ select, initialModels, initialSelected }: Props) {
  const [options, setOptions] = useState(initialModels)
  const [selected, setSelected] = useState(initialSelected)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    let active = true
    const loadInitialModels = async () => {
      try {
        const response = await fetch('/api/settings', { cache: 'no-store' })
        if (!response.ok) return
        const settings = await response.json() as {
          model?: string
          ai_model_capabilities?: ModelCatalog
        }
        if (!active) return
        const next = optionsFromCatalog({
          catalog: settings.ai_model_capabilities ?? {},
          activeModel: settings.model ?? '',
        })
        setOptions(next.options)
        setSelected(next.selected)
      } catch {
        // Keep any initial options as a fallback if settings are unavailable.
      }
    }
    void loadInitialModels()
    return () => { active = false }
  }, [])

  useEffect(() => {
    const onUpdate = (event: Event) => {
      const update = (event as CustomEvent<PickerUpdate>).detail
      const next = optionsFromCatalog(update)
      setOptions(next.options)
      setSelected(next.selected)
      setSaving(false)
    }
    const onChange = async () => {
      const next = select.value
      if (!next || next === selected) return
      const prior = selected
      setSelected(next)
      setSaving(true)
      try {
        const response = await fetch('/api/settings/model-capabilities', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ assignments: { text_generation: next } }) })
        const result = await response.json()
        if (!response.ok) throw new Error(result.error || 'Could not switch chat model.')
        dispatchBridgeEvent(select.ownerDocument, 'tara:settings-refresh-request')
        dispatchBridgeEvent(select.ownerDocument.getElementById('toast') || select, 'tara:toast-show', { message: `Chat model changed to ${options.find(option => option.id === next)?.label || next}.` })
      } catch (error) {
        setSelected(prior)
        setSaving(false)
        dispatchBridgeEvent(select.ownerDocument.getElementById('toast') || select, 'tara:toast-show', { message: `Could not switch chat model. ${error instanceof Error ? error.message : String(error)}` })
      }
    }

    select.addEventListener('tara:model-picker-updated', onUpdate)
    select.addEventListener('change', onChange)
    return () => {
      select.removeEventListener('tara:model-picker-updated', onUpdate)
      select.removeEventListener('change', onChange)
    }
  }, [select, selected, options])

  useEffect(() => {
    select.value = selected
    select.disabled = saving || options.length < 2
  }, [options, saving, select, selected])

  if (!options.length) {
    return <option value="">No chat model</option>
  }

  return (
    <>
      {options.map((option) => (
        <option key={option.id} value={option.id}>
          {option.label}
        </option>
      ))}
    </>
  )
}
