import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

export type Approval = { key: string; label: string; enabled: boolean }
type PermissionKey = 'web_access.public_get' | 'web_access.public_all_methods' | 'web_access.private_all_methods'
type Props = { mount: HTMLElement; initialApprovals?: Approval[] }

const permissions: { key: PermissionKey; label: string; description: string }[] = [
  { key: 'web_access.public_get', label: 'Public HTTP and HTTPS websites · GET only', description: 'Read public websites over unencrypted HTTP and verified HTTPS. Tara sends GET requests only.' },
  { key: 'web_access.public_all_methods', label: 'Public HTTP and HTTPS websites · All standard methods', description: 'Access public websites and web apps over HTTP or HTTPS with GET, HEAD, OPTIONS, POST, PUT, PATCH, and DELETE.' },
  { key: 'web_access.private_all_methods', label: 'Public and local/private apps · All standard methods', description: 'Also allows Tara to contact local and private network apps, including loopback and LAN addresses, with the standard methods listed above.' },
]

export default function ApprovalSettings({ mount }: Props) {
  const [enabled, setEnabled] = useState<Record<string, boolean>>({})
  const [search, setSearch] = useState({ provider: 'google', country: 'IN', google_cx: '', google_configured: false, brave_configured: false })
  const [apiKey, setApiKey] = useState('')
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState<string | null>(null)

  const refresh = async () => {
    try {
      const response = await fetch('/api/settings', { cache: 'no-store' })
      const data = await response.json()
      if (!response.ok) throw new Error(data.error || 'Could not load Tara’s web permissions.')
      setEnabled(data.web_permissions || {})
      setSearch((current) => ({ ...current, ...(data.web_search || {}) }))
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Could not load Tara’s web permissions.'
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message })
    } finally { setLoading(false) }
  }

  const saveSearch = async (clearKey = false) => {
    setSaving('web-search')
    try {
      const response = await fetch('/api/settings/web-search', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...search, api_key: apiKey, clear_key: clearKey }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || result.message || 'Could not save web search settings.')
      setApiKey('')
      await refresh()
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: 'Web search settings saved.' })
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Could not save web search settings.'
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message })
    } finally { setSaving(null) }
  }

  useEffect(() => { void refresh() }, [mount])

  const change = async (permission: PermissionKey, value: boolean) => {
    const previous = enabled
    setEnabled((current) => ({ ...current, [permission]: value }))
    setSaving(permission)
    try {
      const response = await fetch('/api/settings/web-permission', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ permission, enabled: value }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not update the web permission.')
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: 'Web access permission saved.' })
    } catch (error) {
      setEnabled(previous)
      const message = error instanceof Error ? error.message : 'Could not update the web permission.'
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message })
    } finally { setSaving(null) }
  }

  return <>
    <li className="settings-item settings-item-column">
      <div className="settings-item-main">
        <div className="settings-item-title">Web search provider</div>
        <div className="settings-item-desc">Choose which search API Tara uses. API keys are stored in macOS Keychain.</div>
      </div>
      <div className="settings-form-grid">
        <label>Provider<select value={search.provider} disabled={loading || saving !== null} onChange={(event) => setSearch({ ...search, provider: event.currentTarget.value })}>
          <option value="google">Google Custom Search</option><option value="brave">Brave Search API</option><option value="disabled">Disabled</option>
        </select></label>
        <label>Country code<input value={search.country} maxLength={2} disabled={loading || saving !== null} onChange={(event) => setSearch({ ...search, country: event.currentTarget.value.toUpperCase() })} /></label>
        {search.provider === 'google' && <label>Google Search Engine ID<input value={search.google_cx} disabled={loading || saving !== null} onChange={(event) => setSearch({ ...search, google_cx: event.currentTarget.value })} placeholder="Programmable Search Engine ID" /></label>}
        {search.provider !== 'disabled' && <label>API key<input type="password" autoComplete="new-password" value={apiKey} disabled={loading || saving !== null} onChange={(event) => setApiKey(event.currentTarget.value)} placeholder={search.provider === 'google' ? (search.google_configured ? 'Key saved · enter a new key to replace' : 'Google API key') : (search.brave_configured ? 'Key saved · enter a new key to replace' : 'Brave API key')} /></label>}
        <div className="settings-item-actions">
          <button type="button" disabled={loading || saving !== null} onClick={() => void saveSearch()}>{saving === 'web-search' ? 'Saving…' : 'Save search settings'}</button>
          {search.provider !== 'disabled' && (search.provider === 'google' ? search.google_configured : search.brave_configured) && <button type="button" disabled={loading || saving !== null} onClick={() => void saveSearch(true)}>Remove saved key</button>}
        </div>
        <div className="settings-item-desc">Google Custom Search requires an existing Google API key and engine ID. Brave Search requires a Brave API key. Tara does not fall back to Bing.</div>
      </div>
    </li>
    {permissions.map((permission) => <li className="settings-item" key={permission.key}>
      <div className="settings-item-main">
        <div className="settings-item-title">{permission.label}</div>
        <div className="settings-item-desc">{permission.description}</div>
      </div>
      <input type="checkbox" checked={enabled[permission.key] === true} disabled={loading || saving !== null}
        aria-label={`Allow ${permission.label}`} onChange={(event) => void change(permission.key, event.currentTarget.checked)} />
    </li>)}
    <li className="settings-note">Tara checks every web search, page read, and web app request against these grants. Permissions are saved by protocol and scope; Tara does not save visited URLs as approvals. Local/private access can expose services on this Mac or network, so enable it only when you need it.</li>
  </>
}
