import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

export type ReadinessItem = {
  key: string
  label: string
  category?: string
  ready: boolean
  unavailable?: boolean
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
    const text = item.instructions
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

  const openSpeakerProfiles = () => {
    const settingsNav = mount.ownerDocument.querySelector<HTMLElement>('.settings-tabs[role="tablist"]')
    if (settingsNav) dispatchBridgeEvent(settingsNav, 'tara:settings-open-pane', { pane: 'speaker-profiles' })
  }

  const categoryItems = (category?: string) => state.requirements.filter((item) => item.category === category)

  return <>
    <p className="settings-note">Tara checks the software and model files used by each capability. Select an item to see setup steps. The copy button copies those steps whether the item is ready or missing.</p>
    <div className="readiness-list">
      {state.requirements.map((item, index) => {
        const isExpanded = expanded.has(item.key)
        const previousCategory = index > 0 ? state.requirements[index - 1].category : undefined
        return <div key={item.key}>
          {item.category && item.category !== previousCategory && (() => {
            const items = categoryItems(item.category)
            const ready = items.filter((entry) => entry.ready).length
            const percent = items.length ? Math.round(ready / items.length * 100) : 0
            const unavailable = items.length > 0 && items.every((entry) => entry.unavailable)
            const status = unavailable ? 'Not available in this build' : ready === items.length ? 'Ready' : ready > 0 ? 'Partially ready' : 'Set up when needed'
            return <div className="readiness-category-heading">
              <h4 className="readiness-category">{item.category}</h4>
              <span className="readiness-category-status">{status} · {ready}/{items.length}</span>
              <div className="readiness-category-progress" role="progressbar" aria-label={`${item.category} readiness`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}><span style={{ width: `${percent}%` }} /></div>
            </div>
          })()}
          <div className={`readiness-item${item.ready ? ' ready' : ' blocked'}${isExpanded ? ' expanded' : ''}`}>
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
            <div className="readiness-instructions-text">{item.instructions}</div>
          </div>
          </div>
        </div>
      })}
    </div>
    <p className="settings-note" aria-live="polite">{state.summary}</p>
    <p className="settings-note installation-path-note">{state.installationNote}</p>
    <button className="memory-close" type="button" onClick={openSpeakerProfiles}>Open speaker profiles</button>
  </>
}
