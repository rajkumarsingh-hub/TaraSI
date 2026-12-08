import { useEffect, useState, type FormEvent } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'
import { requestConfirmation } from './confirmRequest'

export default function McpServerForm({ mount }: { mount: HTMLFormElement }) {
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')
  const [pending, setPending] = useState(false)

  const connect = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const normalizedName = name.trim()
    const endpoint = url.trim()
    if (!normalizedName || !endpoint) {
      notify('Enter a name and public HTTPS MCP endpoint.')
      return
    }
    if (!/^https:\/\//i.test(endpoint)) {
      notify('MCP servers must use HTTPS.')
      return
    }
    const confirmed = await requestConfirmation(
      mount.ownerDocument,
      `Connect to ${normalizedName} at ${endpoint}? Tara will inspect the public HTTPS endpoint to list its tools. Each tool call will still ask you to approve its destination and arguments.`,
    )
    if (!confirmed) return
    setPending(true)
    try {
      const response = await fetch('/api/settings/mcp', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: normalizedName, url: endpoint }),
      })
      const server = await response.json()
      if (!response.ok) throw new Error(server.error || 'Could not connect to the MCP server.')
      const list = mount.ownerDocument.getElementById('mcpServersList')
      if (list) {
        let servers: Array<Record<string, unknown>> = []
        try {
          const current = JSON.parse(list.dataset.mcpServersState || '{}')
          if (Array.isArray(current.servers)) servers = current.servers
        } catch { /* refresh from the connected server response */ }
        const nextState = { servers: [...servers.filter((item) => item.id !== server.id), server] }
        list.dataset.mcpServersState = JSON.stringify(nextState)
        dispatchBridgeEvent(list, 'tara:mcp-servers-state', nextState)
      }
      setName('')
      setUrl('')
      notify(`Connected ${server.name} with ${server.tool_count} tools.`)
    } catch (error) {
      notify(error instanceof Error ? error.message : 'Could not connect to the MCP server.')
    } finally {
      setPending(false)
    }
  }

  useEffect(() => {
    const handleSubmit = (event: Event) => { void connect(event as unknown as FormEvent<HTMLFormElement>) }
    mount.addEventListener('submit', handleSubmit)
    return () => mount.removeEventListener('submit', handleSubmit)
  }, [mount, connect])

  const notify = (message: string) => dispatchBridgeEvent(
    mount.ownerDocument.getElementById('toast') || mount,
    'tara:toast-show',
    { message },
  )

  return <>
    <input id="mcpServerName" maxLength={80} placeholder="Connection name" aria-label="MCP connection name" value={name} disabled={pending} onChange={(event) => setName(event.currentTarget.value)} />
    <input id="mcpServerUrl" type="url" placeholder="https://example.com/mcp" aria-label="Public HTTPS MCP endpoint" value={url} disabled={pending} onChange={(event) => setUrl(event.currentTarget.value)} />
    <button type="submit" disabled={pending}>{pending ? 'Connecting…' : 'Connect'}</button>
  </>
}
