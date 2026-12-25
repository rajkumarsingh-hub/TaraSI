import { useEffect, useRef, useState, type KeyboardEvent } from 'react'

const tabs = [
  { id: 'overview', label: 'Overview' },
  { id: 'models', label: 'AI models' },
  { id: 'skills', label: 'Skills' },
  { id: 'tools', label: 'MCP tools' },
  { id: 'storage', label: 'Save locations' },
  { id: 'operations', label: 'Operation log' },
] as const

type TabId = typeof tabs[number]['id']
type Props = { nav: HTMLElement; initialTab: TabId }

export default function SettingsTabs({ nav, initialTab }: Props) {
  const [activeTab, setActiveTab] = useState<TabId>(initialTab)
  const mounted = useRef(false)

  useEffect(() => {
    const syncTab = (event: Event) => {
      const tab = (event as CustomEvent<{ tab?: string }>).detail?.tab
      if (tabs.some((item) => item.id === tab)) setActiveTab(tab as TabId)
    }
    const openPane = (event: Event) => {
      const pane = (event as CustomEvent<{ pane?: string }>).detail?.pane
      if (pane !== 'speaker-profiles') return
      setActiveTab('overview')
      const CustomEventInFrame = nav.ownerDocument.defaultView?.CustomEvent
      if (CustomEventInFrame) nav.dispatchEvent(new CustomEventInFrame('tara:settings-tab-state', { detail: { tab: 'overview' } }))
      const overviewNav = nav.ownerDocument.getElementById('overviewSettingsNav')
      if (overviewNav && CustomEventInFrame) overviewNav.dispatchEvent(new CustomEventInFrame('tara:settings-open-pane', { detail: { pane } }))
    }
    const shortcut = nav.ownerDocument.getElementById('openProfilesTab')
    const openProfiles = () => {
      const EventInFrame = nav.ownerDocument.defaultView?.CustomEvent
      if (EventInFrame) nav.dispatchEvent(new EventInFrame('tara:settings-open-pane', { detail: { pane: 'speaker-profiles' } }))
    }
    shortcut?.addEventListener('click', openProfiles)
    nav.addEventListener('tara:settings-tab-state', syncTab)
    nav.addEventListener('tara:settings-open-pane', openPane)
    return () => {
      shortcut?.removeEventListener('click', openProfiles)
      nav.removeEventListener('tara:settings-tab-state', syncTab)
      nav.removeEventListener('tara:settings-open-pane', openPane)
    }
  }, [nav])

  useEffect(() => {
    const document = nav.ownerDocument
    nav.dataset.activeTab = activeTab
    for (const tab of tabs) {
      const panel = document.getElementById(`tab-${tab.id}`)
      if (panel) {
        panel.hidden = tab.id !== activeTab
        panel.classList.toggle('hidden', tab.id !== activeTab)
      }
    }
    const selected = nav.querySelector<HTMLButtonElement>(`[data-tab="${activeTab}"]`)
    if (!selected) return
    const navBounds = nav.getBoundingClientRect()
    const selectedBounds = selected.getBoundingClientRect()
    if (activeTab === 'overview' || activeTab === 'models') nav.scrollLeft = 0
    else if (selectedBounds.left < navBounds.left) nav.scrollLeft += selectedBounds.left - navBounds.left
    else if (selectedBounds.right > navBounds.right) nav.scrollLeft += selectedBounds.right - navBounds.right
  }, [activeTab, nav])

  useEffect(() => {
    if (!mounted.current) { mounted.current = true; return }
    const labels: Record<TabId, string> = { overview: 'Overview', models: 'AI models', skills: 'Skills', storage: 'Save locations', tools: 'MCP tools', operations: 'Operation log' }
    const subtitles: Record<TabId, string> = {
      overview: 'Adjust Tara’s local settings',
      models: 'Browse local AI models and capabilities',
      skills: 'Manage Tara’s skills and connected tools',
      storage: 'Adjust Tara’s local settings',
      tools: 'Manage Tara’s skills and connected tools',
      operations: 'Review and manage generation activity',
    }
    const title = nav.ownerDocument.getElementById('workspaceTitle')
    const subtitle = nav.ownerDocument.getElementById('workspaceSubtitle')
    const CustomEventInFrame = nav.ownerDocument.defaultView?.CustomEvent
    if (title && CustomEventInFrame) title.dispatchEvent(new CustomEventInFrame('tara:workspace-title', { detail: { text: `Settings - ${labels[activeTab]}` } }))
    if (subtitle && CustomEventInFrame) subtitle.dispatchEvent(new CustomEventInFrame('tara:workspace-subtitle', { detail: { text: subtitles[activeTab] } }))
  }, [activeTab, nav])

  const selectTab = (tab: TabId) => {
    setActiveTab(tab)
    const CustomEventInFrame = nav.ownerDocument.defaultView?.CustomEvent
    if (CustomEventInFrame) {
      nav.dispatchEvent(new CustomEventInFrame('tara:settings-tab-state', { detail: { tab } }))
    }
  }

  const handleKeyDown = (event: KeyboardEvent<HTMLButtonElement>, currentTab: TabId) => {
    const currentIndex = tabs.findIndex((tab) => tab.id === currentTab)
    let nextIndex = currentIndex
    if (event.key === 'ArrowRight') nextIndex = (currentIndex + 1) % tabs.length
    else if (event.key === 'ArrowLeft') nextIndex = (currentIndex - 1 + tabs.length) % tabs.length
    else if (event.key === 'Home') nextIndex = 0
    else if (event.key === 'End') nextIndex = tabs.length - 1
    else return

    event.preventDefault()
    const nextTab = tabs[nextIndex]
    nav.querySelector<HTMLButtonElement>(`[data-tab="${nextTab.id}"]`)?.focus()
    selectTab(nextTab.id)
  }

  return <>
    {tabs.map((tab) => <button
      key={tab.id}
      type="button"
      role="tab"
      data-tab={tab.id}
      aria-selected={activeTab === tab.id}
      aria-controls={`tab-${tab.id}`}
      tabIndex={activeTab === tab.id ? 0 : -1}
      onClick={() => selectTab(tab.id)}
      onKeyDown={(event) => handleKeyDown(event, tab.id)}
    >{tab.label}</button>)}
  </>
}
