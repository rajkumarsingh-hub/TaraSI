import { dispatchBridgeEvent } from './bridgeEvent'

export type DiscoverySnapshot = {
  enabled?: boolean
  interval_days?: number
  last_checked_at?: string
  status?: string
  report?: { candidates?: Array<Record<string, unknown>>; errors?: Array<{ task?: string }>; notice?: string } | null
  specifications?: { memory_gb?: number; free_disk_gb?: number }
  installed_models?: string[]
  ollama_installed?: boolean
  running?: boolean
}

export function discoveryStatus(data: DiscoverySnapshot) {
  const checked = data.last_checked_at ? new Date(data.last_checked_at).toLocaleString() : 'Not checked yet'
  return `${data.running ? 'Checking model sources…' : `Status: ${data.status || 'not checked'}`} · Last check: ${checked}${data.enabled ? '' : ' · Monthly checks paused'}`
}

export async function refreshDiscovery(document: Document) {
  const [response, setupResponse] = await Promise.all([
    fetch('/api/settings/model-discovery', { cache: 'no-store' }),
    fetch('/api/models/setup', { cache: 'no-store' }),
  ])
  const data = await response.json() as DiscoverySnapshot
  const setup = await setupResponse.json() as { active_install?: { status?: string } | null; error?: string }
  if (!response.ok) throw new Error((data as DiscoverySnapshot & { error?: string }).error || 'Could not load model discovery status.')
  if (!setupResponse.ok) throw new Error(setup.error || 'Could not check active model operations.')
  const active = setup.active_install
  const state = {
    candidates: data.report?.candidates || [],
    installed_models: data.installed_models || [],
    specifications: data.specifications || {},
    ollama_installed: Boolean(data.ollama_installed),
    running: Boolean(data.running),
    operation_active: Boolean(active && ['queued', 'running', 'cancelling'].includes(active.status || '')),
    empty_message: data.report ? 'No models match these filters. Try another task or search term.' : 'No catalog results yet. Refresh to discover open models.',
    errors_message: data.report?.errors?.length ? `Some task sources could not be checked: ${data.report.errors.map((error) => error.task).join(', ')}.` : '',
    notice: data.report?.notice || '',
  }
  const candidates = document.getElementById('modelDiscoveryCandidates')
  if (candidates) {
    candidates.dataset.modelDiscoveryCandidatesState = JSON.stringify(state)
    dispatchBridgeEvent(candidates, 'tara:model-discovery-candidates-state', state)
  }
  return { data, setup, state }
}
