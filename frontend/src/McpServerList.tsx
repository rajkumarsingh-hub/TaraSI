import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'
import { EmptyState } from './StateViews'

type Server = { id: string; name: string; status: string; tool_count?: number; error?: string; tools?: string[] }
type State = { servers: Server[]; pendingId?: string }
type Props = { mount: HTMLUListElement; initialState: State }

export default function McpServerList({ mount, initialState }: Props) {
  const [state, setState] = useState(initialState)

  useEffect(() => {
    const syncState = (event: Event) => {
      const detail = (event as CustomEvent<{servers:Server[]}>).detail
      if (detail) setState(detail)
    }
    mount.addEventListener('tara:mcp-servers-state', syncState)
    return () => {
      mount.removeEventListener('tara:mcp-servers-state', syncState)
    }
  }, [mount])

  const disconnect = async (server: Server) => {
    setState((current) => ({ ...current, pendingId: server.id }))
    try {
      const response = await fetch('/api/settings/mcp/remove', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: server.id }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || `Could not disconnect ${server.name}.`)
      setState((current) => {
        const next = { servers: current.servers.filter((item) => item.id !== server.id), pendingId: undefined }
        mount.dataset.mcpServersState = JSON.stringify(next)
        return next
      })
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: `Disconnected ${server.name}.` })
    } catch (error) {
      setState((current) => ({ ...current, pendingId: undefined }))
      const message = error instanceof Error ? error.message : `Could not disconnect ${server.name}.`
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message })
    }
  }

  return <>
    {state.servers.length ? state.servers.map((server) => <li className="settings-item" key={server.id}>
      <div className="settings-item-main">
        <div className="settings-item-title">{server.name}</div>
        <div className="settings-item-desc">{server.status === 'connected' ? 'Connected' : 'Unavailable'} · {server.tool_count || 0} tools{server.error ? ` · ${server.error}` : ''}</div>
        <div className="settings-item-source">{(server.tools || []).join(', ')}</div>
      </div>
      <button type="button" className="memory-close" disabled={state.pendingId === server.id} onClick={() => disconnect(server)}>Disconnect</button>
    </li>) : <EmptyState as="li" className="settings-empty" message="No MCP servers are connected." />}
  </>
}
