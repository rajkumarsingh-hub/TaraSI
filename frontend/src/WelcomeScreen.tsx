import { useCallback, useLayoutEffect, useRef, useState } from 'react'

type Props = { mount: HTMLElement }
type FirstRunState = { visible: boolean; title: string; text: string }

const initialState: FirstRunState = { visible: false, title: 'Set up Tara’s first model', text: 'Add a local text model to start chatting with Tara.' }
const actions = [
  { id: 'welcomeVideo', title: 'Video studio', description: 'Plan a scene, generate video, and review the result.' },
  { id: 'welcomeModels', title: 'Model library', description: 'See hardware fit and add AI capabilities when you need them.' },
  { id: 'welcomeTools', title: 'Skills & tools', description: 'Connect MCP tools and manage Tara’s skills.' },
]

export default function WelcomeScreen({ mount }: Props) {
  const firstRun = useRef<HTMLDivElement>(null)
  const attachFirstRun = useCallback((element: HTMLDivElement | null) => {
    firstRun.current = element
    if (element) element.dataset.reactFirstRunSetup = 'true'
  }, [])
  const [state, setState] = useState<FirstRunState>(() => {
    try {
      const parsed = JSON.parse(mount.ownerDocument.getElementById('firstRunSetup')?.dataset.firstRunState || '{}')
      if (typeof parsed.visible === 'boolean' && typeof parsed.title === 'string' && typeof parsed.text === 'string') return parsed
    } catch { /* use the initial state */ }
    return initialState
  })

  useLayoutEffect(() => {
    const element = firstRun.current
    const updateVisibility = (event: Event) => {
      const visible = (event as CustomEvent<{ visible?: boolean }>).detail?.visible
      if (typeof visible === 'boolean') mount.classList.toggle('hidden', !visible)
    }
    mount.addEventListener('tara:welcome-visibility', updateVisibility)
    if (!element) return () => mount.removeEventListener('tara:welcome-visibility', updateVisibility)
    const update = (event: Event) => {
      const next = (event as CustomEvent<FirstRunState>).detail
      if (next && typeof next.visible === 'boolean' && typeof next.title === 'string' && typeof next.text === 'string') setState(next)
    }
    element.addEventListener('tara:first-run-setup-state', update)
    return () => {
      mount.removeEventListener('tara:welcome-visibility', updateVisibility)
      element.removeEventListener('tara:first-run-setup-state', update)
    }
  }, [mount])

  const openModels = () => mount.ownerDocument.dispatchEvent(new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)('tara:first-run-open-models'))
  const openAction = (id: string) => {
    const eventName = id === 'welcomeVideo' ? 'tara:open-video-studio' : id === 'welcomeModels' ? 'tara:first-run-open-models' : 'tara:first-run-open-tools'
    mount.ownerDocument.dispatchEvent(new (mount.ownerDocument.defaultView?.CustomEvent || CustomEvent)(eventName, { detail: id === 'welcomeVideo' ? { view: 'category-videos', newProject: true } : undefined }))
  }

  return <>
    <img className="brand-mark welcome-mark" src="/tara-logo.png" alt="Tara logo" />
    <h1>What’s on your mind?</h1>
    <p>Chat, create, and connect tools from one place. Your local models and connected capabilities stay under your control.</p>
    <div ref={attachFirstRun} className="first-run-card" id="firstRunSetup" hidden={!state.visible}>
      <div><strong id="firstRunTitle">{state.title}</strong><p id="firstRunText">{state.text}</p></div>
      <button type="button" id="firstRunButton" onClick={openModels}>Explore models</button>
    </div>
    <div className="welcome-note"><span className="green-dot" aria-hidden="true" /> Local-first · configurable tools</div>
    <div className="welcome-actions" aria-label="Tara capabilities">
      {actions.map(action => <button key={action.id} type="button" id={action.id} onClick={() => openAction(action.id)}>
        <strong>{action.title}</strong><span>{action.description}</span>
      </button>)}
    </div>
  </>
}
