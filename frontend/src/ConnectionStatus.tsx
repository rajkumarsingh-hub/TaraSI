import { useEffect, useState } from 'react'

type HealthResponse = {
  ok: boolean
  model: string
  ollama_ready: boolean
  ollama_installed: boolean
  model_provider?: string
  llama_cpp_ready?: boolean
  llama_cpp_installed?: boolean
  configured_ready?: boolean
  runtime_state?: { status?: string; message?: string }
}

type ConnectionState = {
  label: string
  offline: boolean
  disconnected: boolean
}

const connecting: ConnectionState = {
  label: 'Connecting…',
  offline: false,
  disconnected: false,
}

// The first health request can construct the chat service and wait for
// Keychain approval while encrypted databases are initialized. Keep one
// request pending for the worker's full authorization window instead of
// retrying and stacking duplicate startup requests.
const HEALTH_CHECK_TIMEOUT_MS = 300_000
const HEALTH_RETRY_MS = 10_000

function stateFromHealth(health: HealthResponse): ConnectionState {
  if (!health.ok) throw new Error('Tara is unavailable.')
  const provider = health.model_provider || (health.model.startsWith('llama.cpp:') ? 'llama.cpp' : 'ollama')
  if (health.runtime_state?.status === 'error') {
    return { label: `Model unavailable · ${health.runtime_state.message || health.model}`, offline: true, disconnected: false }
  }
  if (health.runtime_state?.status === 'loading') {
    return { label: `Tara running · loading ${health.model}`, offline: false, disconnected: false }
  }
  if (provider === 'configured local engine') {
    return {
      label: health.configured_ready ? `Ready · ${health.model} · local engine` : `Tara running · loading ${health.model}`,
      offline: false,
      disconnected: false,
    }
  }
  if (provider === 'llama.cpp') {
    const model = health.model.replace(/^llama\.cpp:/, '')
    const ready = Boolean(health.llama_cpp_ready)
    return {
      label: ready ? `Ready · ${model} · llama.cpp` : `Tara running · loading ${model} · llama.cpp`,
      offline: !ready,
      disconnected: false,
    }
  }
  return {
    label: health.ollama_ready
      ? `Ready · ${health.model} · Ollama`
      : health.ollama_installed
        ? 'Tara running · add a text model · Ollama'
        : 'Tara running · set up a local model · Ollama',
    offline: !health.ollama_ready,
    disconnected: false,
  }
}

async function readHealth(): Promise<ConnectionState> {
  const controller = new AbortController()
  let timeout = 0
  try {
    const timedOut = new Promise<never>((_resolve, reject) => {
      timeout = window.setTimeout(() => {
        controller.abort()
        reject(new Error('Tara health check timed out.'))
      }, HEALTH_CHECK_TIMEOUT_MS)
    })
    const response = await Promise.race([
      fetch('/api/health', { cache: 'no-store', signal: controller.signal }),
      timedOut,
    ])
    if (!response.ok) throw new Error('Tara is unavailable.')
    return stateFromHealth((await response.json()) as HealthResponse)
  } finally {
    window.clearTimeout(timeout)
  }
}

export default function ConnectionStatus({ mount }: { mount: HTMLElement }) {
  const [status, setStatus] = useState(connecting)

  useEffect(() => {
    let active = true
    let timeout: number | undefined
    let retryDelay = 5000

    const refresh = async () => {
      try {
        const next = await readHealth()
        if (active) {
          setStatus(next)
          retryDelay = 5000
        }
      } catch {
        if (active) {
          setStatus({ label: 'Tara disconnected', offline: false, disconnected: true })
          retryDelay = HEALTH_RETRY_MS
        }
      } finally {
        if (active) timeout = window.setTimeout(refresh, retryDelay)
      }
    }

    void refresh()
    return () => {
      active = false
      if (timeout !== undefined) window.clearTimeout(timeout)
    }
  }, [])

  useEffect(() => {
    mount.classList.toggle('offline', status.offline)
    mount.classList.toggle('disconnected', status.disconnected)
  }, [mount, status])

  return (
    <>
      <span className="green-dot" aria-hidden="true" />
      <span role="status" aria-live="polite" aria-atomic="true">{status.label}</span>
    </>
  )
}
