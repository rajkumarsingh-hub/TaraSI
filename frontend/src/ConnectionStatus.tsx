import { useEffect, useState } from 'react'

type HealthResponse = {
  ok: boolean
  model: string
  ollama_ready: boolean
  ollama_installed: boolean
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

function stateFromHealth(health: HealthResponse): ConnectionState {
  if (!health.ok) throw new Error('Tara is unavailable.')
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
  const response = await fetch('/api/health', { cache: 'no-store' })
  if (!response.ok) throw new Error('Tara is unavailable.')
  return stateFromHealth((await response.json()) as HealthResponse)
}

export default function ConnectionStatus({ mount }: { mount: HTMLElement }) {
  const [status, setStatus] = useState(connecting)

  useEffect(() => {
    let active = true
    let timeout: number | undefined

    const refresh = async () => {
      try {
        const next = await readHealth()
        if (active) setStatus(next)
      } catch {
        if (active) {
          setStatus({ label: 'Tara disconnected', offline: false, disconnected: true })
        }
      } finally {
        if (active) timeout = window.setTimeout(refresh, 5000)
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
