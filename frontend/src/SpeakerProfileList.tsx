import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'
import { hasNativeRequestBroker, requestConfirmation } from './confirmRequest'
import { requestAdminPassword, requestTextInput } from './adminRequests'

type Person = {
  id: string
  name: string
  is_primary?: boolean
  is_admin?: boolean
  languages: string[]
  pending_languages?: string[]
  sample_counts?: Record<string, number>
}
type State = { profiles: Person[]; adminConfigured: boolean; languageNames: Record<string, string> }
type Props = { mount: HTMLUListElement; initialState: State }

export default function SpeakerProfileList({ mount, initialState }: Props) {
  const [state, setState] = useState(initialState)
  const [pending, setPending] = useState('')
  useEffect(() => {
    const syncState = (event: Event) => {
      const detail = (event as CustomEvent<State>).detail
      if (detail) setState(detail)
    }
    mount.addEventListener('tara:speaker-profiles-state', syncState)
    return () => mount.removeEventListener('tara:speaker-profiles-state', syncState)
  }, [mount])

  const request = async (action: 'rename' | 'preview' | 'export' | 'delete', profile: Person, language?: string) => {
    const key = `${action}:${profile.id}:${language || ''}`
    setPending(key)
    const notify = (message: string) => dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message })
    try {
      if (action === 'preview') {
        const languageName = state.languageNames[language || ''] || language || ''
        const doc = mount.ownerDocument
        const availability = { blocked: false }
        dispatchBridgeEvent(doc, 'tara:voice-preview-availability-request', { availability })
        if (availability.blocked) throw new Error('Stop the current recording before previewing an enrollment.')
        // Dispatch getUserMedia synchronously from the Preview click. WebKit can
        // reject the request if an admin-password dialog or other await comes first.
        const stream = await new Promise<MediaStream>((resolve, reject) => dispatchBridgeEvent(doc, 'tara:microphone-request', {
          constraints: { audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } }, resolve, reject,
        }))
        try {
          const MediaRecorderInFrame = doc.defaultView?.MediaRecorder
          if (!MediaRecorderInFrame) throw new Error('Audio recording is unavailable in this browser.')
          const mime = ['audio/webm;codecs=opus', 'audio/mp4'].find(type => MediaRecorderInFrame.isTypeSupported(type)) || ''
          const recorder = new MediaRecorderInFrame(stream, mime ? { mimeType: mime } : undefined)
          const recordingType = recorder.mimeType || mime || 'application/octet-stream'
          const chunks: BlobPart[] = []
          const blob = await new Promise<Blob>((resolve, reject) => {
            recorder.ondataavailable = event => { if (event.data.size) chunks.push(event.data) }
            recorder.onerror = () => reject(new Error('The preview recording failed.'))
            recorder.onstop = () => resolve(new Blob(chunks, { type: recordingType }))
            recorder.start()
            notify(`Speak naturally in ${languageName} for four seconds to test this enrollment.`)
            doc.defaultView?.setTimeout(() => { if (recorder.state === 'recording') recorder.stop() }, 4000)
          })
          const query = `profile_id=${encodeURIComponent(profile.id)}&language=${encodeURIComponent(language || '')}`
          const response = await fetch(`/api/voice/profiles/preview?${query}`, { method: 'POST', headers: { 'Content-Type': blob.type || 'application/octet-stream' }, body: blob })
          const result = await response.json()
          if (!response.ok) throw new Error(result.error || `Could not preview the ${languageName} enrollment.`)
          notify(result.matched ? `Tara recognized ${profile.name} in ${languageName}.` : `Tara matched ${result.profile_name} in ${languageName}, not ${profile.name}.`)
        } finally { stream.getTracks().forEach(track => track.stop()) }
      } else if (action === 'rename') {
        const name = await requestTextInput(mount.ownerDocument, 'Enter a new name for this voice profile:', profile.name)
        if (name === null) return
        if (!name.trim()) { notify('Enter a profile name.'); return }
        const password = await requestAdminPassword(mount.ownerDocument, 'Rename voice profile')
        if (password === null) return
        const response = await fetch('/api/voice/profiles/rename', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ profile_id: profile.id, name, password }) })
        const result = await response.json()
        if (!response.ok) throw new Error(result.error || 'Could not rename the voice profile.')
        notify('Voice profile renamed.')
      } else if (action === 'export') {
        const languageName = state.languageNames[language || ''] || language || ''
        const password = await requestAdminPassword(mount.ownerDocument, `Export ${languageName} enrollment`)
        if (password === null) return
        const response = await fetch('/api/voice/enrollments/export', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ profile_id: profile.id, language, password }) })
        const result = await response.json()
        if (!response.ok) throw new Error(result.error || `Could not export the ${languageName} enrollment.`)
        const blob = new Blob([JSON.stringify(result, null, 2)], { type: 'application/json' })
        const link = mount.ownerDocument.createElement('a')
        link.href = URL.createObjectURL(blob)
        link.download = `${profile.name.replace(/[^a-z0-9_-]+/gi, '_')}-${language}-tara-enrollment.json`
        mount.ownerDocument.body.append(link)
        link.click()
        link.remove()
        window.setTimeout(() => URL.revokeObjectURL(link.href), 30_000)
        notify(`${languageName} enrollment export started. Choose where to save it.`)
      } else {
        const languageName = state.languageNames[language || ''] || language || ''
        if (!hasNativeRequestBroker(mount.ownerDocument)
          && !await requestConfirmation(mount.ownerDocument, `Delete only the ${languageName} enrollment for ${profile.name}? The profile and its other language enrollments will remain.`)) return
        const password = await requestAdminPassword(mount.ownerDocument, `Delete ${languageName} enrollment`)
        if (password === null) return
        const response = await fetch('/api/voice/enrollments/delete', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ profile_id: profile.id, language, password }) })
        const result = await response.json()
        if (!response.ok) throw new Error(result.error || `Could not delete the ${languageName} enrollment.`)
        notify(`${languageName} enrollment deleted. The speaker profile remains.`)
      }
      dispatchBridgeEvent(mount.ownerDocument, 'tara:settings-refresh-request')
    } catch (error) {
      if (error instanceof Error && error.name === 'NotAllowedError') {
        notify('Tara cannot access the microphone. Allow Tara in System Settings → Privacy & Security → Microphone, then quit and reopen Tara before trying Preview again.')
      } else {
        notify(error instanceof Error ? error.message : 'Could not update the voice profile.')
      }
    } finally {
      setPending('')
    }
  }
  const profiles = state.profiles.filter((person) => person.name)

  return <>
    {profiles.length ? profiles.map((person) => {
      const flags = [person.is_primary && 'Primary', person.is_admin && 'Admin'].filter(Boolean).join(' · ')
      return <li className="profile-card" key={person.id}>
        <div className="profile-heading">
          <div className="profile-heading-main">
            <div className="settings-item-title">{person.name}</div>
            <div className="settings-item-desc">{flags || 'Voice profile'} · {person.languages.length} language enrollment(s)</div>
          </div>
          {state.adminConfigured && <div className="profile-actions"><button type="button" className="icon-action-button" title="Rename profile" aria-label={`Rename profile ${person.name}`} disabled={Boolean(pending)} onClick={() => void request('rename', person)}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L8 18l-4 1 1-4Z"/></svg></button></div>}
        </div>
        <div className="profile-enrollments">
          {person.languages.map((code) => {
            const languageName = state.languageNames[code] || code
            return <div className="enrollment-row" key={code}>
              <button type="button" className="enrollment-label enrollment-preview-trigger" title={`Preview ${languageName} enrollment`} aria-label={`Preview ${languageName} enrollment for ${person.name}`} disabled={Boolean(pending)} onClick={() => void request('preview', person, code)}>{languageName} enrollment · {person.sample_counts?.[code] || 3} samples</button>
              <div className="profile-actions">
                {state.adminConfigured && <>
                <button type="button" disabled={Boolean(pending)} onClick={() => void request('export', person, code)}>{pending === `export:${person.id}:${code}` ? 'Exporting…' : 'Export'}</button>
                <button type="button" className="delete-profile" disabled={Boolean(pending)} onClick={() => void request('delete', person, code)}>{pending === `delete:${person.id}:${code}` ? 'Deleting…' : 'Delete'}</button>
                </>}
              </div>
            </div>
          })}
          {(person.pending_languages || []).map((code) => <div className="enrollment-row" key={`pending-${code}`}>
            <div className="enrollment-label">{state.languageNames[code] || code} · incomplete enrollment</div>
          </div>)}
          {!person.languages.length && !person.pending_languages?.length && <div className="settings-empty">No language enrollments yet.</div>}
        </div>
      </li>
    }) : <li className="settings-empty">No saved voice profiles yet. The first person to finish enrollment sets the admin password.</li>}
  </>
}
