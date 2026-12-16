import { useEffect, useState, type SyntheticEvent } from 'react'

type State = { items: string[]; status: string }
type Props = { mount: HTMLElement; initialState: State }
type HistoryAction = { tool: string; provider?: string; query?: string; url?: string; result?: string; arguments?: Record<string, string> }
type ToolEvent = { type?: string; tool?: string; provider?: string; query?: string; url?: string; result?: string; reason?: string }
type RunState = { active?: boolean; activity?: string; startedAt?: number }

function historyActionText(action: HistoryAction) {
  if (action.tool === 'web_search') {
    const args = action.arguments || {}
    const lines = [`Search: ${action.provider || args.provider || 'web search'} · Query: ${action.query || args.query || '[sensitive value hidden]'} · URL: ${action.url || args.request_url || 'hidden'}`]
    if (action.result) lines.push(`Result summary: ${action.result}`)
    return lines
  }
  if (action.tool === 'web_fetch') {
    const args = action.arguments || {}
    const lines = [`Read page: ${action.provider || args.provider || 'public website'} · URL: ${action.url || args.request_url || args.url || 'hidden'}`]
    if (action.result) lines.push(`Result summary: ${action.result}`)
    return lines
  }
  return [`${String(action.tool || 'Action').replaceAll('_', ' ')}${action.result ? ` ${action.result}` : ''}`]
}

function elapsedLabel(seconds: number) {
  const whole = Math.max(0, Math.floor(Number(seconds) || 0))
  const hours = Math.floor(whole / 3600)
  const minutes = Math.floor((whole % 3600) / 60)
  const remainder = whole % 60
  return `${hours ? `${hours}h ` : ''}${hours || minutes ? `${minutes}m ` : ''}${remainder}s`
}

function MessageWorkProgress({ mount, initialState }: Props) {
  const [state, setState] = useState(() => {
    try {
      const actions = JSON.parse(mount.dataset.historyActions || 'null') as HistoryAction[] | null
      if (Array.isArray(actions)) return {
        ...initialState,
        items: actions.flatMap(historyActionText),
        status: actions.length ? 'Completed actions' : 'No actions recorded',
      }
    } catch { /* use the progress state supplied by the controller */ }
    return initialState
  })
  const [duration, setDuration] = useState(Number(mount.dataset.workDurationSeconds || 0))
  const [open, setOpen] = useState(mount.dataset.workOpen !== 'false')
  const [run, setRun] = useState<RunState>(() => {
    try { return JSON.parse(mount.dataset.workRun || '{"active":false}') as RunState }
    catch { return { active: false } }
  })

  useEffect(() => {
    const update = (event: Event) => {
      const next = (event as CustomEvent<State>).detail
      if (next && Array.isArray(next.items) && typeof next.status === 'string') setState(next)
    }
    const updateDuration = (event: Event) => {
      const seconds = (event as CustomEvent<{ seconds?: number }>).detail?.seconds
      if (typeof seconds === 'number' && Number.isFinite(seconds)) setDuration(seconds)
    }
    const updateOpen = (event: Event) => {
      const value = (event as CustomEvent<{ open?: boolean }>).detail?.open
      if (typeof value === 'boolean') setOpen(value)
    }
    const updateToolEvent = (event: Event) => {
      const detail = (event as CustomEvent<ToolEvent>).detail || {}
      let lines: string[] = []
      if (detail.type === 'tool_start' && detail.tool === 'web_search') {
        lines = [`Search: ${detail.provider || 'web search'} · Query: ${detail.query || '[sensitive value hidden]'} · URL: ${detail.url || 'hidden'}`]
      } else if (detail.type === 'tool_start' && detail.tool === 'web_fetch') {
        lines = [`Read page: ${detail.provider || 'public website'} · URL: ${detail.url || 'hidden'}`]
      } else if (detail.type === 'tool_skipped') {
        lines = [detail.reason || 'Search skipped; no request was sent.']
      } else if (detail.type === 'tool_result' && detail.result && (detail.tool === 'web_search' || detail.tool === 'web_fetch')) {
        lines = [`Result summary: ${detail.result}`]
      }
      if (lines.length) setState(current => ({ ...current, items: [...current.items, ...lines] }))
    }
    const updateRun = (event: Event) => {
      const detail = (event as CustomEvent<RunState>).detail || {}
      setRun(detail)
    }
    mount.addEventListener('tara:message-work-state', update)
    mount.addEventListener('tara:message-work-duration', updateDuration)
    mount.addEventListener('tara:message-work-open', updateOpen)
    mount.addEventListener('tara:message-work-tool-event', updateToolEvent)
    mount.addEventListener('tara:message-work-run', updateRun)
    try {
      const current = JSON.parse(mount.dataset.workState || '{}') as State
      if (Array.isArray(current.items) && typeof current.status === 'string') {
        let historyActions: HistoryAction[] | null = null
        try {
          const parsed = JSON.parse(mount.dataset.historyActions || 'null')
          if (Array.isArray(parsed)) historyActions = parsed
        } catch { /* use the controller state */ }
        setState(previous => historyActions
          ? { ...current, items: historyActions.flatMap(historyActionText), status: historyActions.length ? 'Completed actions' : 'No actions recorded' }
          : { ...current, items: current.items.length ? current.items : previous.items })
      }
    } catch { /* keep the initial progress state */ }
    setDuration(Number(mount.dataset.workDurationSeconds || 0))
    setOpen(mount.dataset.workOpen !== 'false')
    return () => {
      mount.removeEventListener('tara:message-work-state', update)
      mount.removeEventListener('tara:message-work-duration', updateDuration)
      mount.removeEventListener('tara:message-work-open', updateOpen)
      mount.removeEventListener('tara:message-work-tool-event', updateToolEvent)
      mount.removeEventListener('tara:message-work-run', updateRun)
    }
  }, [mount])

  useEffect(() => {
    if (!run.active || !run.startedAt) return
    const updateElapsed = () => {
      const seconds = Math.max(0, (Date.now() - run.startedAt!) / 1000)
      setDuration(seconds)
      setState(current => ({ ...current, status: `${run.activity || 'Tara is working'} · ${elapsedLabel(seconds)}` }))
    }
    updateElapsed()
    const timer = setInterval(updateElapsed, 1000)
    return () => clearInterval(timer)
  }, [run])

  const toggle = (event: SyntheticEvent<HTMLDetailsElement>) => {
    const value = event.currentTarget.open
    setOpen(value)
    mount.dataset.workOpen = String(value)
  }

  return <>
    {run.active && <div className="assistant-thinking-bubble" role="status" aria-live="polite">{run.activity || 'Tara is thinking'}</div>}
    <details className="work" open={open} onToggle={toggle}>
      <summary>{duration > 0 ? `Tara’s progress & summary - Worked for ${elapsedLabel(duration)}` : 'Tara’s progress & summary'}</summary>
      <ul className="work-list">
        {state.items.map((item, index) => <li key={`${index}:${item}`}>{item}</li>)}
        <li className="work-status" role="status" aria-live="polite">{state.status}</li>
      </ul>
    </details>
  </>
}

export default MessageWorkProgress
