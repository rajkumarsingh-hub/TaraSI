import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

export default function AdminPasswordChange({ mount }: { mount: HTMLFormElement }) {
  const [saving, setSaving] = useState(false)
  const [open, setOpen] = useState(false)
  useEffect(() => {
    const submit = (event: Event) => {
      event.preventDefault()
      if (saving) return
      const form = mount
      const fields = Object.fromEntries(new FormData(form).entries())
      setSaving(true)
      void (async () => {
        try {
          const response = await fetch('/api/voice/admin/password', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(fields) })
          const result = await response.json()
          if (!response.ok) throw new Error(result.error || 'Could not change the admin password.')
          form.reset()
          setOpen(false)
          dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: 'Admin password changed.' })
        } catch (error) {
          dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: error instanceof Error ? error.message : 'Could not change the admin password.' })
        } finally { setSaving(false) }
      })()
    }
    mount.addEventListener('submit', submit)
    return () => mount.removeEventListener('submit', submit)
  }, [mount, saving])
  if (!open) return <button type="button" className="text-link" onClick={() => setOpen(true)}>Change password</button>
  return <>
    <h4>Change admin password</h4>
    <label>Current password<input type="password" name="current_password" autoComplete="current-password" required /></label>
    <label>New password<input type="password" name="new_password" autoComplete="new-password" minLength={8} maxLength={20} pattern="(?=.*[a-z])(?=.*[A-Z])(?=.*[0-9])(?=.*[^A-Za-z0-9]).{8,20}" title="Use 8–20 characters with an uppercase letter, a lowercase letter, a number, and a special character." required /></label>
    <label>Confirm new password<input type="password" name="confirm_password" autoComplete="new-password" minLength={8} maxLength={20} pattern="(?=.*[a-z])(?=.*[A-Z])(?=.*[0-9])(?=.*[^A-Za-z0-9]).{8,20}" title="Use 8–20 characters with an uppercase letter, a lowercase letter, a number, and a special character." required /></label>
    <div className="admin-password-actions">
      <button type="submit" className="password-save-button" title={saving ? 'Saving password' : 'Save password'} aria-label={saving ? 'Saving password' : 'Save password'} disabled={saving}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2Z"/><path d="M17 21v-8H7v8M7 3v5h8"/></svg></button>
      <button type="button" className="password-cancel-button" disabled={saving} onClick={() => { mount.reset(); setOpen(false) }}>Cancel</button>
    </div>
    <p className="settings-note password-rules">Use 8–20 characters, including an uppercase letter, a lowercase letter, a number, and a special character. The confirmation must match.</p>
  </>
}
