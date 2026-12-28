import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'
import { requestConfirmation } from './confirmRequest'
import { EmptyState, LoadingState } from './StateViews'

type Choice = {
  id: string; name: string; display_name?: string; memory_gb: number; size_gb: number
  provider?: string; license?: string; recommended_context_window?: number; warning?: string
  recommended?: boolean; description?: string; source_url?: string; license_url?: string
  gguf?: { repo: string; quant: string }
}
type State = {
  loaded?: boolean
  specifications: { memory_gb?: number; free_disk_gb?: number }
  text_model: { runner_installed: boolean; llama_installed?: boolean; model_refs?: Record<string, string>; installed_models: string[]; selected: string; suggested: Choice[] }
  operation_active: boolean
}
type Props = { mount: HTMLElement; initialState: State }

export default function RecommendedChatModels({ mount, initialState }: Props) {
  const [state, setState] = useState(initialState)
  const [pending, setPending] = useState('')
  useEffect(() => {
    const sync = (event: Event) => {
      const next = (event as CustomEvent<State>).detail
      if (next) setState({ ...next, loaded: true })
    }
    mount.addEventListener('tara:recommended-model-state', sync)
    return () => {
      mount.removeEventListener('tara:recommended-model-state', sync)
    }
  }, [mount])

  const request = async (action: 'select' | 'download', choice: Choice) => {
    if (pending) return
    if (action === 'download') {
      const yes = await requestConfirmation(mount.ownerDocument,
        `Tara detected ${state.specifications.memory_gb} GB unified memory and ${state.specifications.free_disk_gb} GB free. ${choice.display_name || choice.name} needs about ${choice.size_gb} GB of disk and ${choice.memory_gb} GB of runtime memory.${choice.warning ? `\n\nMemory warning: ${choice.warning}` : ''}\n\nDownload and configure it for Tara chat?`)
      if (!yes) return
    }
    setPending(choice.id)
    try {
      const endpoint = action === 'select' ? '/api/settings/model-capabilities' : '/api/models/install'
      const body = action === 'select'
        ? { assignments: { text_generation: state.text_model.model_refs?.[choice.name] || `ollama:${choice.name}` } }
        : choice.gguf
          ? { model_id: 'hf_gguf', provider: 'llama.cpp', curated_id: choice.id, repo: choice.gguf.repo, quant: choice.gguf.quant, accepted_terms: true }
          : { model_id: `ollama:${choice.id}`, accepted_terms: true }
      const response = await fetch(endpoint, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || `Could not ${action} this chat model.`)
      if (action === 'download' && result.job_id) {
        const progress = mount.ownerDocument.getElementById('modelSetupProgress')
        const active = { ...result, model_id: result.model_id || (choice.gguf
          ? `${choice.gguf.repo.replace('/', '--')}-${choice.gguf.quant.toLowerCase()}` : `ollama:${choice.id}`),
          model_name: result.model_name || choice.name }
        if (progress) {
          progress.dataset.setupProgressState = JSON.stringify({ active })
          dispatchBridgeEvent(progress, 'tara:model-setup-progress-state', { active })
        }
      }
      dispatchBridgeEvent(mount.ownerDocument, 'tara:settings-refresh-request')
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', {
        message: action === 'select' ? `${choice.name} selected for chat.` : `${result.model_name || choice.display_name || choice.name} download started.`,
      })
    } catch (error) {
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: error instanceof Error ? error.message : String(error) })
    } finally {
      setPending('')
    }
  }

  const specs = state.specifications || {}
  const textModel = state.text_model
  const isInstalled = (choice: Choice) => textModel.installed_models.includes(choice.name) || Boolean(textModel.model_refs?.[choice.name])
  if (!state.loaded) return <LoadingState message="Loading local model recommendations…" />
  if (textModel.suggested.length === 0) return <EmptyState role="status" message="No chat models are recommended for this device right now." />
  const available = textModel.suggested.filter((choice) => !isInstalled(choice))
  if (available.length === 0) return <p className="catalog-footnote">All recommended chat models are installed. Their details are listed above.</p>
  return <>
    {available.map((choice) => {
      const installed = isInstalled(choice)
      const ready = installed && (textModel.selected === choice.name || textModel.selected === textModel.model_refs?.[choice.name])
      const runtimeInstalled = choice.gguf ? Boolean(textModel.llama_installed) : textModel.runner_installed
      const compatible = runtimeInstalled && Number(specs.memory_gb || 0) >= choice.memory_gb && Number(specs.free_disk_gb || 0) >= choice.size_gb + 2
      const hasMemory = Number(specs.memory_gb || 0) >= Number(choice.memory_gb || 0)
      const hasDisk = Number(specs.free_disk_gb || 0) >= Number(choice.size_gb || 0) + 2
      const badge = ready ? 'Ready for chat' : !runtimeInstalled ? (choice.gguf ? 'llama.cpp required' : 'Ollama required') : !hasMemory ? `Needs ${choice.memory_gb} GB · has ${specs.memory_gb} GB` : !hasDisk ? `Needs ${Number(choice.size_gb) + 2} GB free disk` : choice.warning ? 'Tight memory fit' : choice.recommended ? 'Recommended' : 'Compatible'
      const description = ready ? 'Selected local language model.' : installed ? 'Installed and ready to select for chat.' : choice.description || (textModel.runner_installed ? 'Local model for chat and compatible Tara tasks.' : 'Install the Ollama model runner, then return here to add this model.')
      const source = choice.source_url || choice.license_url || 'https://ollama.com/library'
      return <article className="model-setup-card" key={choice.id}>
        <header><h4>{choice.display_name || choice.name} · local chat</h4><span className={`compatibility-pill ${compatible ? '' : 'blocked'}`}>{badge}</span></header>
        <p>{description}</p>
        <div className="model-setup-specs">
          {[
            ['Memory', `${choice.memory_gb} GB`], ['Download', `~${choice.size_gb} GB`],
            ['Runtime', choice.gguf ? 'llama.cpp' : choice.provider || 'Ollama'], ['License', choice.license || 'Review license'],
            ...(choice.recommended_context_window ? [['Tara context cap', `${Number(choice.recommended_context_window).toLocaleString()} tokens`]] : []),
          ].map(([label, value]) => <div key={label}><small>{label}</small><strong>{value}</strong></div>)}
        </div>
        {choice.warning && <p className="model-setup-warning">{choice.warning}</p>}
        <p>Model source: <a href={source} rel="noreferrer">Open model card or library</a></p>
        {installed
          ? <button type="button" className={`model-install-button${ready ? ' is-selected' : ''}`} disabled={ready || pending === choice.id} onClick={() => request('select', choice)}>{ready ? 'Selected for chat' : pending === choice.id ? 'Selecting…' : 'Use this model'}</button>
          : <button type="button" className="model-install-button" disabled={!compatible || state.operation_active || pending === choice.id} onClick={() => request('download', choice)}>{pending === choice.id ? 'Preparing…' : `Download ${choice.size_gb} GB`}</button>}
        {!choice.gguf && !textModel.runner_installed && <p>Ollama is not installed. Download the official app from ollama.com, install it, then reopen Tara. <a href="https://ollama.com/download/mac" rel="noreferrer">Get Ollama for macOS</a></p>}
        <div data-model-progress-key={choice.gguf ? `${choice.gguf.repo.replace('/', '--')}-${choice.gguf.quant.toLowerCase()}` : choice.id} />
      </article>
    })}
  </>
}
