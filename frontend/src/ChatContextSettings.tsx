import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type WindowOption = { value: string; label: string }
type ContextState = {
  options: WindowOption[]
  contextWindow: string
  historyLimit: string
  modelSupport: string
  saving?: boolean
}

const defaultOptions = [8192, 16384, 32768, 65536, 131072, 262144].map((value) => ({
  value: String(value),
  label: `${value / 1024}K tokens`,
}))

type Props = { mount: HTMLElement; initialState: ContextState }

export default function ChatContextSettings({ mount, initialState }: Props) {
  const [state, setState] = useState(initialState)

  useEffect(() => {
    const syncState = (event: Event) => {
      const detail = (event as CustomEvent<ContextState>).detail
      if (detail) setState(detail)
    }
    const syncSaving = (event: Event) => {
      const saving = (event as CustomEvent<{ saving?: boolean }>).detail?.saving
      if (typeof saving === 'boolean') setState((current) => ({ ...current, saving }))
    }
    mount.addEventListener('tara:chat-context-state', syncState)
    mount.addEventListener('tara:chat-context-saving', syncSaving)
    return () => {
      mount.removeEventListener('tara:chat-context-state', syncState)
      mount.removeEventListener('tara:chat-context-saving', syncSaving)
    }
  }, [mount])

  const requestSave = async (contextWindow: string, historyLimit: string) => {
    const previous = state
    setState((current) => ({ ...current, contextWindow, historyLimit, saving: true }))
    try {
      const response = await fetch('/api/settings/context', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ context_window: Number(contextWindow), conversation_history_limit: historyLimit }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not save chat context settings.')
      setState((current) => ({ ...current, contextWindow: String(result.context_window ?? contextWindow), historyLimit: String(result.conversation_history_limit ?? historyLimit), saving: false }))
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: 'Chat context settings saved.' })
    } catch (error) {
      setState({ ...previous, saving: false })
      const message = error instanceof Error ? error.message : 'Could not save chat context settings.'
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message })
    }
  }

  return <>
    <h3>Chat context</h3>
    <p className="settings-note">Choose how much context Tara can use and how many prior turns from this conversation to include. Context choices adapt to the active model’s declared limit.</p>
    <div className="output-directory-grid">
      <label>Context window<select
        id="contextWindowSelect"
        aria-label="Context window"
        value={state.contextWindow}
        disabled={state.saving}
        onChange={(event) => requestSave(event.currentTarget.value, state.historyLimit)}
      >
        {(state.options.length ? state.options : defaultOptions).map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
      </select></label>
      <label>Conversation history<select
        id="conversationHistorySelect"
        aria-label="Conversation history"
        value={state.historyLimit}
        disabled={state.saving}
        onChange={(event) => requestSave(state.contextWindow, event.currentTarget.value)}
      >
        <option value="all">All prior turns</option>
        <option value="24">Last 24 turns</option>
        <option value="12">Last 12 turns</option>
        <option value="6">Last 6 turns</option>
      </select></label>
    </div>
    <small className="settings-note" id="contextWindowModelSupport">{state.modelSupport}</small>
  </>
}
