import { useEffect, useState, type KeyboardEvent } from 'react'

const tabs = [
  { id: 'prompt', elementId: 'videoUpdatedPromptTab', label: 'Story plan', panel: 'videoUpdatedPromptPanel' },
  { id: 'projects', elementId: 'videoProjectsTab', label: 'Saved projects', panel: 'videoProjectsPanel' },
  { id: 'setup', elementId: 'videoSetupTab', label: 'Local Setup', panel: 'videoSetupPanel' },
] as const

type TabId = typeof tabs[number]['id']
type PaneId = TabId | 'library' | 'create'

export default function VideoStudioTabs({ nav, projectList, initialTab }: { nav: HTMLElement; projectList?: HTMLElement | null; initialTab: PaneId }) {
  const [activeTab, setActiveTab] = useState<PaneId>(() => {
    const current = nav.dataset.activePane
    return current === 'library' || current === 'create' || tabs.some((tab) => tab.id === current) ? current as PaneId : initialTab
  })
  const [promptDisabled, setPromptDisabled] = useState(true)
  const [projectCount, setProjectCount] = useState('0')

  useEffect(() => {
    const syncFromLegacy = () => {
      // The legacy video controller publishes its requested pane before it
      // emits tara:video-pane-state. Prefer that request over the old tab's
      // aria-selected value while the React state update is committing.
      const requestedPane = nav.dataset.activePane
      if (requestedPane === 'library' || requestedPane === 'create' || tabs.some((tab) => tab.id === requestedPane)) {
        setActiveTab(requestedPane as PaneId)
      }
      const selected = tabs.find((tab) => nav.querySelector<HTMLElement>(`#${tab.elementId}`)?.getAttribute('aria-selected') === 'true')
      if (requestedPane !== 'library' && requestedPane !== 'create' && !tabs.some((tab) => tab.id === requestedPane)) {
        if (selected) setActiveTab(selected.id)
        else if (activeTab !== 'library') setActiveTab('library')
      }
      setPromptDisabled(nav.querySelector<HTMLElement>('#videoUpdatedPromptTab')?.hasAttribute('disabled') ?? true)
      setProjectCount(String(projectList?.children.length ?? nav.querySelector('#videoProjectCount')?.textContent ?? '0'))
    }
    const observer = new MutationObserver(syncFromLegacy)
    observer.observe(nav, { subtree: true, childList: true, attributes: true, characterData: true })
    if (projectList) observer.observe(projectList, { childList: true })
    syncFromLegacy()
    return () => observer.disconnect()
  }, [nav, projectList, activeTab])

  useEffect(() => {
    const onPaneState = (event: Event) => {
      const pane = (event as CustomEvent<{ pane?: string }>).detail?.pane
      if (pane === 'library' || pane === 'create' || tabs.some((tab) => tab.id === pane)) setActiveTab(pane as PaneId)
    }
    nav.addEventListener('tara:video-pane-state', onPaneState)
    return () => nav.removeEventListener('tara:video-pane-state', onPaneState)
  }, [nav])

  useEffect(() => {
    const document = nav.ownerDocument
    nav.dataset.activePane = activeTab
    for (const tab of tabs) {
      const panel = document.getElementById(tab.panel)
      if (panel) panel.hidden = activeTab !== tab.id
    }
    const editor = document.getElementById('videoCreatePanel')
    if (editor) editor.hidden = activeTab !== 'create'
    const library = document.getElementById('studioLibraryPanel')
    if (library) library.hidden = activeTab !== 'library'
    document.getElementById('videoContent')?.scrollTo({ top: 0 })
  }, [activeTab, nav])

  useEffect(() => {
    if (activeTab === 'library' || activeTab === 'create') return
    const tab = tabs.find((item) => item.id === activeTab)
    const button = tab && nav.querySelector<HTMLButtonElement>(`#${tab.elementId}`)
    if (!button) return
    const navBounds = nav.getBoundingClientRect()
    const buttonBounds = button.getBoundingClientRect()
    if (buttonBounds.left < navBounds.left) nav.scrollLeft += buttonBounds.left - navBounds.left
    else if (buttonBounds.right > navBounds.right) nav.scrollLeft += buttonBounds.right - navBounds.right
  }, [activeTab, nav])

  const selectTab = (tab: TabId) => {
    if (tab === 'prompt' && promptDisabled) return
    setActiveTab(tab)
    const CustomEventInFrame = nav.ownerDocument.defaultView?.CustomEvent
    if (CustomEventInFrame) nav.dispatchEvent(new CustomEventInFrame('tara:video-tab-request', { detail: { tab } }))
  }

  const handleKeyDown = (event: KeyboardEvent<HTMLButtonElement>, current: TabId) => {
    const available = tabs.filter((tab) => tab.id !== 'prompt' || !promptDisabled)
    const index = available.findIndex((tab) => tab.id === current)
    let next = index
    if (event.key === 'ArrowRight') next = (index + 1) % available.length
    else if (event.key === 'ArrowLeft') next = (index - 1 + available.length) % available.length
    else if (event.key === 'Home') next = 0
    else if (event.key === 'End') next = available.length - 1
    else return
    event.preventDefault()
    const target = available[next]
    nav.querySelector<HTMLButtonElement>(`#${target.elementId}`)?.focus()
    selectTab(target.id)
  }

  return <>
    {tabs.map((tab) => <button
      key={tab.id}
      id={tab.elementId}
      type="button"
      role="tab"
      aria-selected={activeTab === tab.id}
      aria-controls={tab.panel}
      tabIndex={activeTab === tab.id ? 0 : -1}
      disabled={tab.id === 'prompt' && promptDisabled}
      onClick={() => selectTab(tab.id)}
      onKeyDown={(event) => handleKeyDown(event, tab.id)}
    >{tab.label}{tab.id === 'projects' && <> <span className="video-tab-count" id="videoProjectCount">{projectCount}</span></>}</button>)}
  </>
}
