import { useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'
import { requestAdminPassword } from './adminRequests'

type Props = { mount: HTMLElement }

export default function ProfileAdminActions({ mount }: Props) {
  const [pending, setPending] = useState('')
  const request = async (action: 'primary' | 'transfer') => {
    const profileId = mount.ownerDocument.getElementById('adminTargetProfile') as HTMLSelectElement | null
    if (!profileId?.value) {
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: 'Choose an enrolled profile first.' })
      return
    }
    setPending(action)
    try {
      const password = await requestAdminPassword(mount.ownerDocument, action === 'primary' ? 'Set primary voice profile' : 'Transfer admin role')
      if (password === null) return
      const response = await fetch(action === 'primary' ? '/api/voice/admin/primary' : '/api/voice/admin/transfer', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ profile_id: profileId.value, password }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || `Could not ${action === 'primary' ? 'set the primary profile' : 'transfer the admin role'}.`)
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', {
        message: action === 'primary' ? 'Primary voice profile updated.' : 'Admin role transferred. The admin password remains required for protected changes.',
      })
      dispatchBridgeEvent(mount.ownerDocument, 'tara:settings-refresh-request')
    } catch (error) {
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: error instanceof Error ? error.message : 'Could not update voice profile administration.' })
    } finally {
      setPending('')
    }
  }
  return <div className="profile-action-buttons">
    <button className="memory-close" id="setPrimaryProfileButton" type="button" disabled={Boolean(pending)} onClick={() => void request('primary')}>{pending === 'primary' ? 'Saving…' : 'Set primary profile'}</button>
    <button className="memory-close" id="transferAdminButton" type="button" disabled={Boolean(pending)} onClick={() => void request('transfer')}>{pending === 'transfer' ? 'Transferring…' : 'Transfer admin role'}</button>
  </div>
}
