import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

export type ReadinessItem = {
  key: string
  label: string
  ready: boolean
  readyText: string
  missingText: string
  instructions: string
}

export type ReadinessState = {
  requirements: ReadinessItem[]
  summary: string
  installationNote: string
}

type Props = { mount: HTMLElement; initialState: ReadinessState }

const copyIcon = <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
  <rect x="8" y="8" width="12" height="13" rx="2" />
  <path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h3" />
</svg>

export default function VoiceReadinessSettings({ mount, initialState }: Props) {
  const [state, setState] = useState(initialState)
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set())

  useEffect(() => {
    const sync = (event: Event) => {
      const next = (event as CustomEvent<ReadinessState>).detail
      if (next) {
        setState(next)
        setExpanded(new Set())
      }
    }
    mount.addEventListener('tara:voice-readiness-state', sync)
    return () => mount.removeEventListener('tara:voice-readiness-state', sync)
  }, [mount])

  const requestCopy = async (item: ReadinessItem) => {
    const text = item.ready ? 'This requirement is ready on this Mac.' : item.instructions
    try {
      if (mount.ownerDocument.defaultView?.navigator.clipboard?.writeText) await mount.ownerDocument.defaultView.navigator.clipboard.writeText(text)
      else throw new Error('Browser clipboard access is unavailable.')
    } catch {
      try {
        const response = await fetch('/api/clipboard', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }) })
        const result = await response.json()
        if (!response.ok) throw new Error(result.error || 'Could not copy instructions.')
      } catch (error) {
        dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: `Could not copy instructions: ${error instanceof Error ? error.message : String(error)}` })
        return
      }
    }
    dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: 'Instructions copied.' })
  }

  const readyCount = state.requirements.filter((item) => item.ready).length
  const progress = state.requirements.length ? Math.round(readyCount / state.requirements.length * 100) : 0

  return <>
    <h3>Local voice enrollment readiness</h3>
    <p className="settings-note">Tara checks each local requirement and shows which step needs attention.</p>
    <div className="readiness-list">
      {state.requirements.map((item) => {
        const isExpanded = expanded.has(item.key)
        return <div className={`readiness-item${item.ready ? ' ready' : ' blocked'}${isExpanded ? ' expanded' : ''}`} key={item.key}>
          <button
            type="button"
            className="readiness-header"
            aria-expanded={isExpanded}
            aria-controls={`readiness-details-${item.key}`}
            onClick={() => setExpanded((current) => {
              const next = new Set(current)
              if (next.has(item.key)) next.delete(item.key)
              else next.add(item.key)
              return next
            })}
          >
            <span className="readiness-icon">{item.ready ? '✓' : '!'}</span>
            <span className="readiness-label">{item.label}</span>
            <span className="readiness-state">{item.ready ? item.readyText : item.missingText}</span>
          </button>
          <div id={`readiness-details-${item.key}`} className="readiness-details" hidden={!isExpanded}>
            <div className="readiness-copy-row">
              <button type="button" className="readiness-copy" title="Copy instructions" aria-label={`Copy ${item.label} instructions`} onClick={() => requestCopy(item)}>{copyIcon}</button>
            </div>
            <div className="readiness-instructions-text">{item.ready ? 'This requirement is ready on this Mac.' : item.instructions}</div>
          </div>
        </div>
      })}
    </div>
    <div className="readiness-progress" role="progressbar" aria-label="Voice enrollment readiness" aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress}>
      <span style={{ width: `${progress}%` }} />
    </div>
    <p className="settings-note" aria-live="polite">{state.summary}</p>
    <p className="settings-note">{state.installationNote}</p>
    <button className="memory-close" type="button" onClick={() => dispatchBridgeEvent(mount.ownerDocument.querySelector('.settings-tabs') || mount, 'tara:settings-tab-request', { tab: 'profiles' })}>Open speaker profiles</button>
  </>
}
