import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { invoke } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'
import { isTauriRuntime } from './isTauriRuntime'

type ApprovalRequest = {
  host: HTMLElement
  question: string
  alwaysLabel: string
  alwaysDecision: 'always' | 'reenable'
  allowAlways?: boolean
  answer: (decision: 'once' | 'always' | 'reenable' | 'cancel') => Promise<void>
}

export default function ToolApprovalPrompt({ mount }: { mount: HTMLElement }) {
  const [request, setRequest] = useState<ApprovalRequest | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    const onRequest = (event: Event) => {
      const next = (event as CustomEvent<ApprovalRequest>).detail
      setBusy(false)
      setRequest(next?.host?.isConnected ? next : null)
    }
    mount.ownerDocument.addEventListener('tara:tool-approval-request', onRequest)
    return () => mount.ownerDocument.removeEventListener('tara:tool-approval-request', onRequest)
  }, [mount])

  useEffect(() => {
    // The host is hidden while idle to avoid taking up space. Reveal it when
    // an API authorization is pending; otherwise the native broker waits for
    // a decision that the user cannot see or make.
    mount.hidden = !request
    return () => { mount.hidden = true }
  }, [mount, request])

  useEffect(() => {
    if (!isTauriRuntime()) return
    let unlisten: (() => void) | undefined
    void listen<{ request_id: string; question: string }>('permission-request', ({ payload }) => {
      setBusy(false)
      setRequest({
        host: mount,
        question: payload.question,
        alwaysLabel: '',
        alwaysDecision: 'always',
        allowAlways: false,
        answer: async (decision) => {
          await invoke('permission_decide', {
            requestId: payload.request_id,
            decision: decision === 'once' ? 'once' : 'cancel',
          })
        },
      })
    }).then((stop) => { unlisten = stop }).catch(() => undefined)
    return () => unlisten?.()
  }, [mount])

  if (!request || !request.host.isConnected) return null
  const choose = async (decision: 'once' | 'always' | 'reenable' | 'cancel') => {
    if (busy) return
    setBusy(true)
    try { await request.answer(decision) }
    finally { setRequest(null); setBusy(false) }
  }
  return createPortal(<div className="confirmation" role="group" aria-label="Tool permission request">
    <div className="confirm-question">{request.question}</div>
    <div className="confirm-actions">
      <button className="approve" type="button" disabled={busy} onClick={() => void choose('once')}>Allow once</button>
      {request.allowAlways !== false && <button className="approve" type="button" disabled={busy} onClick={() => void choose(request.alwaysDecision)}>{request.alwaysLabel}</button>}
      <button className="decline" type="button" disabled={busy} onClick={() => void choose('cancel')}>Cancel</button>
    </div>
  </div>, request.host)
}
