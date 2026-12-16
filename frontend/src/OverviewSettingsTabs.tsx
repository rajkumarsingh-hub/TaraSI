import { useEffect, useState, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import HardwareDetectionSettings from './HardwareDetectionSettings'
import VideoRulesSettings from './VideoRulesSettings'

const tabs = [
  ['database-encryption', 'Database Encryption'],
  ['voice-library', 'Voice Library'],
  ['video-languages', 'Video Languages'],
  ['video-rules', 'Video Rules'],
  ['speaker-profiles', 'Speaker Profiles'],
  ['appearance', 'Appearance'],
  ['chat-context', 'Chat Context'],
  ['software-readiness', 'Local Software Readiness'],
  ['hardware', 'Hardware'],
  ['web-access', 'Web Access Permissions'],
] as const
type TabId = typeof tabs[number][0]

export default function OverviewSettingsTabs({ nav }: { nav: HTMLElement }) {
  const [active, setActive] = useState<TabId>('database-encryption')
  const select = (id: TabId) => setActive(id)
  useEffect(() => {
    const sync = (event: Event) => {
      const pane = (event as CustomEvent<{ pane?: string }>).detail?.pane
      if (tabs.some(([id]) => id === pane)) setActive(pane as TabId)
    }
    nav.addEventListener('tara:settings-open-pane', sync)
    return () => nav.removeEventListener('tara:settings-open-pane', sync)
  }, [nav])
  useEffect(() => {
    const doc = nav.ownerDocument
    for (const [id] of tabs) {
      const panel = doc.querySelector<HTMLElement>(`[data-settings-pane="${id}"]`)
      if (panel) { panel.hidden = id !== active; panel.setAttribute('role', 'tabpanel'); panel.setAttribute('aria-labelledby', `overview-tab-${id}`) }
    }
    const button = nav.querySelector<HTMLButtonElement>(`[data-overview-tab="${active}"]`)
    button?.scrollIntoView?.({ block: 'nearest' })
  }, [active, nav])
  const keyDown = (event: KeyboardEvent<HTMLButtonElement>, current: TabId) => {
    const index = tabs.findIndex(([id]) => id === current)
    const target = event.key === 'ArrowDown' ? (index + 1) % tabs.length : event.key === 'ArrowUp' ? (index - 1 + tabs.length) % tabs.length : event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : -1
    if (target < 0) return
    event.preventDefault()
    const id = tabs[target][0]
    select(id)
    nav.querySelector<HTMLButtonElement>(`[data-overview-tab="${id}"]`)?.focus()
  }
  const hardwareMount = nav.ownerDocument.getElementById('hardwareDetectionSettings')
  const videoRulesMount = nav.ownerDocument.getElementById('videoRulesSettings')
  return <>{tabs.map(([id, label]) => <button key={id} type="button" role="tab" id={`overview-tab-${id}`} data-overview-tab={id} aria-selected={id === active} aria-controls={`overview-panel-${id}`} tabIndex={id === active ? 0 : -1} onClick={() => select(id)} onKeyDown={(event) => keyDown(event, id)}>{label}</button>)}
    {hardwareMount && createPortal(<HardwareDetectionSettings />, hardwareMount)}
    {videoRulesMount && createPortal(<VideoRulesSettings active={active === 'video-rules'} />, videoRulesMount)}
  </>
}
