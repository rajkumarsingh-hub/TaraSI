import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

export type Approval = { key: string; label: string; enabled: boolean }

type Props = { mount: HTMLElement; initialApprovals: Approval[] }

export default function ApprovalSettings({ mount, initialApprovals }: Props) {
  const [approvals, setApprovals] = useState(initialApprovals)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    const sync = (event: Event) => {
      const next = (event as CustomEvent<Approval[]>).detail
      if (Array.isArray(next)) {
        setApprovals(next)
        setSaving(false)
      }
    }
    mount.addEventListener('tara:approvals-state', sync)
    return () => mount.removeEventListener('tara:approvals-state', sync)
  }, [mount])

  const change = async (approval: Approval, enabled: boolean) => {
    const previous = approvals
    setApprovals((current) => current.map((item) => item.key === approval.key ? { ...item, enabled } : item))
    setSaving(true)
    try {
      const response = await fetch('/api/settings/approval', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ key: approval.key, enabled }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not update the saved approval.')
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: 'Saved approval updated.' })
    } catch (error) {
      setApprovals(previous)
      const message = error instanceof Error ? error.message : 'Could not update the saved approval.'
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message })
    } finally {
      setSaving(false)
    }
  }

  return <>
    {approvals.length === 0
      ? <li className="settings-empty">No saved approvals yet. Choose “Always allow this” in a confirmation to add one.</li>
      : approvals.map((approval) => <li className="settings-item" key={approval.key}>
        <div className="settings-item-main">
          <div className="settings-item-title">{approval.label}</div>
          <div className="settings-item-desc">{approval.enabled ? 'Enabled for this exact action.' : 'Disabled. Tara will ask again before doing this.'}</div>
        </div>
        <input
          type="checkbox"
          checked={approval.enabled}
          disabled={saving}
          aria-label={`${approval.enabled ? 'Disable' : 'Enable'} approval: ${approval.label}`}
          onChange={(event) => change(approval, event.currentTarget.checked)}
        />
      </li>)}
  </>
}
