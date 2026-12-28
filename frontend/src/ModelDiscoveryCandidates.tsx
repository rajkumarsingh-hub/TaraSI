import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { dispatchBridgeEvent } from './bridgeEvent'
import { requestConfirmation } from './confirmRequest'
import { EmptyState, ErrorState } from './StateViews'

type Variant = { quant: string; size_bytes?: number; download_gb?: number; minimum_memory_gb?: number }
type Candidate = {
  id: string; task: string; downloads?: number; license?: string; last_modified?: string; url: string
  gguf_variants?: Variant[]; estimated_storage_bytes?: number
  vision_projectors?: Array<{ filename: string; size_bytes?: number; sha256?: string }>
  evaluations?: Array<{ dataset?: string; task_type?: string; metric_name?: string; metric_type?: string; metric_value?: string | number }>
}
type InstalledLlamaModel = { id: string; name?: string }
type CatalogState = { candidates: Candidate[]; installed_models: string[]; llama_cpp_models?: InstalledLlamaModel[]; llama_cpp_installed?: boolean; specifications: { memory_gb?: number; free_disk_gb?: number }; ollama_installed: boolean; running: boolean; operation_active: boolean; empty_message: string; errors_message: string; notice: string }
type Props = { mount: HTMLElement; initialState: CatalogState }

const gbFor = (variant?: Variant) => Number(variant?.download_gb || (Number(variant?.size_bytes || 0) / 1024 ** 3).toFixed(1) || 0)
const memoryFor = (variant?: Variant, candidate?: Candidate) => variant?.minimum_memory_gb || Math.max(4, Math.floor((Number(variant?.size_bytes || candidate?.estimated_storage_bytes || 0) / 1024 ** 3) * 1.25 + 3))

export default function ModelDiscoveryCandidates({ mount, initialState }: Props) {
  const [state, setState] = useState(initialState)
  const [variants, setVariants] = useState<Record<string, string>>({})
  const [pending, setPending] = useState('')
  const [filters, setFilters] = useState({ search: '', task: '', sort: 'popular' })
  useEffect(() => {
    const sync = (event: Event) => {
      const next = (event as CustomEvent<CatalogState>).detail
      if (next) setState(next)
      setPending('')
    }
    const result = () => setPending('')
    const filter = (event: Event) => {
      const detail = (event as CustomEvent<typeof filters>).detail
      if (detail) setFilters(detail)
    }
    mount.addEventListener('tara:model-discovery-candidates-state', sync)
    mount.addEventListener('tara:model-discovery-candidate-action-result', result)
    mount.addEventListener('tara:model-catalog-filter', filter)
    return () => {
      mount.removeEventListener('tara:model-discovery-candidates-state', sync)
      mount.removeEventListener('tara:model-discovery-candidate-action-result', result)
      mount.removeEventListener('tara:model-catalog-filter', filter)
    }
  }, [mount])

  const install = async (candidate: Candidate, quant: string, provider: 'llama.cpp' | 'ollama', vision: boolean) => {
    const variant = (candidate.gguf_variants || []).find((item) => item.quant === quant)
    if (!variant) return
    const projector = vision ? candidate.vision_projectors?.find((item) => item.sha256) : undefined
    const sizeGb = (Number(variant.size_bytes || 0) + Number(projector?.size_bytes || 0)) / 1024 ** 3
    const minimumMemory = variant.minimum_memory_gb || Math.max(4, Math.floor(sizeGb * 1.25 + 3))
    const yes = await requestConfirmation(mount.ownerDocument, `Tara checked this device: ${state.specifications.memory_gb} GB unified memory and ${state.specifications.free_disk_gb} GB free. ${candidate.id} (${quant}) needs about ${sizeGb.toFixed(1)} GB to download and around ${minimumMemory} GB memory. Review the model card and license first. Download and select it for Tara chat?`)
    if (!yes) return
    setPending(candidate.id)
    try {
      const response = await fetch('/api/models/install', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ model_id: 'hf_gguf', provider, repo: candidate.id, quant, vision, accepted_terms: true }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not start the model download.')
      if (provider === 'llama.cpp') {
        const progress = mount.ownerDocument.getElementById('modelSetupProgress')
        const active = { job_id: result.job_id, model_id: result.model_id, model_name: result.model_name, kind: 'llama_cpp_pull', status: result.status || 'queued', phase: result.phase || 'preflight', progress: result.progress || 'Preparing download…', progress_percent: Number(result.progress_percent || 0), resumable: Boolean(result.resumable) }
        if (progress) {
          progress.dataset.setupProgressState = JSON.stringify({ active })
          dispatchBridgeEvent(progress, 'tara:model-setup-progress-state', { active })
        }
        setState((current) => ({ ...current, operation_active: true }))
        dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: `${result.model_name} download started in Tara. You can cancel or resume it.` })
        return
      }
      const progress = mount.ownerDocument.getElementById('modelSetupProgress')
      if (progress) {
        const active = { job_id: result.job_id, model_id: result.model_id, model_name: result.model_name, kind: result.kind || 'ollama_pull', status: result.status || 'queued', phase: result.phase || 'preflight', progress: result.progress || 'Preparing download…', progress_percent: Number(result.progress_percent || 0), resumable: Boolean(result.resumable) }
        progress.dataset.setupProgressState = JSON.stringify({ active })
        dispatchBridgeEvent(progress, 'tara:model-setup-progress-state', { active })
      }
      setState((current) => ({ ...current, operation_active: true }))
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: `${result.model_name} download started through Ollama.` })
    } catch (error) {
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: error instanceof Error ? error.message : 'Could not start the model download.' })
    } finally {
      setPending('')
    }
  }

  const candidates = state.candidates.filter((candidate) => (!filters.task || candidate.task === filters.task)
    && (!filters.search || `${candidate.id} ${candidate.task} ${candidate.license || ''}`.toLowerCase().includes(filters.search.trim().toLowerCase())))
  candidates.sort((a, b) => filters.sort === 'recent'
    ? String(b.last_modified || '').localeCompare(String(a.last_modified || ''))
    : filters.sort === 'smallest'
      ? Math.min(...(a.gguf_variants || []).map((item) => item.size_bytes || Number.MAX_SAFE_INTEGER)) - Math.min(...(b.gguf_variants || []).map((item) => item.size_bytes || Number.MAX_SAFE_INTEGER))
      : Number(b.downloads || 0) - Number(a.downloads || 0))

  return <>
    {candidates.map((candidate) => {
      const variantsList = candidate.gguf_variants || []
      const hasGguf = variantsList.length > 0
      const installSupported = candidate.task === 'Text generation' || candidate.task === 'Image-text-to-text'
      const initialVariant = installSupported ? (variantsList.find((item) => item.quant === 'Q4_K_M') || variantsList[0]) : undefined
      const quant = variants[candidate.id] || initialVariant?.quant || ''
      const variant = variantsList.find((item) => item.quant === quant)
      const modelName = variant ? `hf.co/${candidate.id}:${variant.quant}` : ''
      const llamaModelId = variant ? `${candidate.id.replace('/', '--')}-${variant.quant.toLowerCase()}` : ''
      const llamaModel = (state.llama_cpp_models || []).find((item) => item.id === llamaModelId)
      const installed = state.installed_models.includes(modelName) || Boolean(llamaModel)
      const sizeGb = gbFor(variant)
      const neededMemory = memoryFor(variant, candidate)
      const providerReady = Boolean(state.llama_cpp_installed || state.ollama_installed)
      const fits = Boolean(variant && providerReady && Number(state.specifications.memory_gb || 0) >= neededMemory && Number(state.specifications.free_disk_gb || 0) >= sizeGb + 2)
      const badge = installed ? 'Installed' : !variant ? 'Review model' : !providerReady ? 'Install llama.cpp or Ollama' : fits ? 'Fits this device' : 'May not fit'
      const evaluations = (candidate.evaluations || []).slice(0, 2).map((row) => `${row.dataset || row.task_type || 'evaluation'} ${row.metric_name || row.metric_type || 'score'} ${row.metric_value ?? ''}`).join(' · ')
      const detail = variant
        ? `GGUF available · ${variant.quant} · about ${sizeGb} GB download · around ${neededMemory} GB memory minimum.${evaluations ? ` Published evaluations: ${evaluations}.` : ''} Popularity is based on Hugging Face downloads.`
        : hasGguf
          ? `GGUF files are available, but Tara does not yet have an installer for ${candidate.task.toLowerCase()}.${evaluations ? ` Published evaluations: ${evaluations}.` : ''}`
          : `No compatible GGUF quant was found in this repository.${evaluations ? ` Published evaluations: ${evaluations}.` : ''}`
      if (installed) {
        const summary = mount.ownerDocument.getElementById('installedInventoryModelSummary')
        const top = mount.ownerDocument.getElementById('installedModelSummary') as HTMLElement | null
        if (top) top.hidden = false
        return summary ? createPortal(<div className="installed-model-summary-row" key={candidate.id}>
          <strong>{candidate.id} · {quant || llamaModel?.id || 'GGUF'}</strong>
          <span>Installed · {llamaModel ? 'llama.cpp' : 'Ollama'} · {candidate.task} · {sizeGb.toFixed(1)} GB · minimum {neededMemory} GB memory · {candidate.license || 'license details in model card'}</span>
          <a href={candidate.url} rel="noopener noreferrer" target="_blank">Model card and license</a>
        </div>, summary) : null
      }
      return <article className="model-catalog-card" key={candidate.id}>
        <header><h4>{candidate.id}</h4><span className={`compatibility-pill ${installed || fits ? '' : 'blocked'}`}>{badge}</span></header>
        <div className="model-catalog-metrics">
          {[candidate.task, `${Number(candidate.downloads || 0).toLocaleString()} downloads`, candidate.license || 'License unknown', `Updated ${candidate.last_modified ? new Date(candidate.last_modified).toLocaleDateString() : 'unknown'}`].map((metric) => <span key={metric}>{metric}</span>)}
        </div>
        <p>{detail}</p>
        <div className="model-catalog-actions">
          <a href={candidate.url} rel="noopener noreferrer" target="_blank">Review model card and license</a>
          {variant && <>
            <select className="catalog-variant" aria-label={`Quantization for ${candidate.id}`} value={quant} onChange={(event) => setVariants((current) => ({ ...current, [candidate.id]: event.currentTarget.value }))}>
              {variantsList.map((item) => <option key={item.quant} value={item.quant}>{item.quant} · {item.size_bytes ? (item.size_bytes / 1024 ** 3).toFixed(1) : '?'} GB</option>)}
            </select>
            <label><select aria-label={`Provider for ${candidate.id}`} value={state.llama_cpp_installed ? 'llama.cpp' : 'ollama'} onChange={(event) => { const select = event.currentTarget; select.dataset.provider = select.value }}>
              <option value="llama.cpp" disabled={!state.llama_cpp_installed}>llama.cpp</option><option value="ollama" disabled={!state.ollama_installed}>Ollama</option>
            </select></label>
            <label><input type="checkbox" aria-label={`Include vision projector for ${candidate.id}`} disabled={!(candidate.vision_projectors || []).some((item) => item.sha256)} /> Include verified vision projector</label>
            <button type="button" className="model-install-button" disabled={installed || !providerReady || state.running || state.operation_active || !fits || pending === candidate.id} onClick={(event) => {
              const actions = event.currentTarget.parentElement
              const provider = actions?.querySelector<HTMLSelectElement>('select[aria-label^="Provider for"]')?.value === 'ollama' ? 'ollama' : 'llama.cpp'
              const vision = Boolean(actions?.querySelector<HTMLInputElement>('input[type=checkbox]')?.checked)
              void install(candidate, quant, provider, vision)
            }}>
              {installed ? 'Installed' : pending === candidate.id ? 'Starting download…' : `Download & use · ${sizeGb} GB`}
            </button>
            {llamaModel && <button type="button" className="model-install-button" onClick={async () => {
              const yes = await requestConfirmation(mount.ownerDocument, `Remove ${candidate.id} (${quant}) and delete its local llama.cpp files?`)
              if (!yes) return
              try {
                const response = await fetch('/api/models/uninstall', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ model_id: `llama.cpp:${llamaModelId}` }) })
                const result = await response.json()
                if (!response.ok) throw new Error(result.error || 'Could not remove the GGUF model.')
                dispatchBridgeEvent(mount.ownerDocument, 'tara:settings-refresh-request', {})
                dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: 'GGUF model removed.' })
              } catch (error) {
                dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: error instanceof Error ? error.message : 'Could not remove the GGUF model.' })
              }
            }}>Remove llama.cpp model</button>}
          </>}
        </div>
        <div data-model-progress-key={candidate.id} />
      </article>
    })}
    {!candidates.length && <EmptyState as="div" className="model-catalog-empty" role="status" message={state.empty_message} />}
    {state.errors_message && <ErrorState className="model-catalog-empty" role="status" message={state.errors_message} />}
    {state.notice && <p className="catalog-footnote">{state.notice}</p>}
  </>
}
