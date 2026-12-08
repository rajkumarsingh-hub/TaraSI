import { useEffect, useState, type FormEvent } from 'react'

type Fact = { id: string | number; text: string }
type ActionPart = { tool: string; result?: string }
type RecentAction = { id: string | number; request: string; actions: ActionPart[]; outcome?: string }
export type MemoryData = { facts: Fact[]; recent_actions: RecentAction[] }
type Result = { action: string; id?: string | number; ok: boolean; message?: string }
type Props = { mount: HTMLElement; initialData: MemoryData }

function EditIcon() {
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m15 5 4 4M4 20l4.2-.8L19 8.4a2.1 2.1 0 0 0-3-3L5.2 16.2 4 20Z"/><path d="M13.5 6.5 17.5 10.5"/></svg>
}

function DeleteIcon() {
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M4 7h16M10 11v6m4-6v6M6 7l1 14h10l1-14M9 7V4h6v3"/></svg>
}

function ExportIcon() {
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 3v12m-5-5 5 5 5-5M4 17v3h16v-3"/></svg>
}

function MemoryRecords({ mount, initialData }: Props) {
  const [data, setData] = useState(initialData)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState('')
  const [feedback, setFeedback] = useState('')

  useEffect(() => {
    const update = (event: Event) => {
      const next = (event as CustomEvent<MemoryData>).detail
      if (next && Array.isArray(next.facts) && Array.isArray(next.recent_actions)) setData(next)
    }
    const result = (event: Event) => {
      const detail = (event as CustomEvent<Result>).detail
      if (!detail) return
      setPending('')
      setFeedback(detail.message || '')
      if (detail.ok && detail.action === 'edit' && String(detail.id) === editingId) setEditingId(null)
    }
    mount.addEventListener('tara:memory-records-state', update)
    mount.addEventListener('tara:memory-record-action-result', result)
    return () => {
      mount.removeEventListener('tara:memory-records-state', update)
      mount.removeEventListener('tara:memory-record-action-result', result)
    }
  }, [mount, editingId])

  const emit = (action: string, detail: Record<string, unknown> = {}) => {
    const EventConstructor = mount.ownerDocument.defaultView?.CustomEvent || CustomEvent
    mount.dispatchEvent(new EventConstructor('tara:memory-record-action', { detail: { action, ...detail } }))
  }

  const startEdit = (fact: Fact) => {
    setEditingId(String(fact.id))
    setDraft(fact.text)
    setFeedback('')
  }

  const saveEdit = (event: FormEvent<HTMLFormElement>, fact: Fact) => {
    event.preventDefault()
    const text = draft.trim()
    if (!text || pending) return
    setPending(`edit:${fact.id}`)
    setFeedback('')
    emit('edit', { id: fact.id, fact: text })
  }

  const remove = (action: 'delete-fact' | 'delete-action', id: string | number) => {
    if (pending) return
    setPending(`${action}:${id}`)
    setFeedback('')
    emit(action, { id })
  }

  const exportSection = (section: 'facts' | 'recent_actions') => emit('export', { section })

  return <>
    <div className="memory-section-heading"><h3>Saved facts</h3><button className="memory-export-button" type="button" title="Export saved facts" aria-label="Export saved facts" disabled={!data.facts.length} onClick={() => exportSection('facts')}><ExportIcon /></button></div>
    <ul className="memory-list" aria-label="Saved facts">
      {data.facts.length ? data.facts.map((fact) => <li className="memory-fact-row" key={fact.id}>
        {editingId === String(fact.id) ? <form className="memory-fact-edit" onSubmit={(event) => saveEdit(event, fact)}>
          <input value={draft} onChange={(event) => setDraft(event.target.value)} maxLength={2000} aria-label="Edit remembered fact" disabled={Boolean(pending)} />
          <button type="submit" disabled={!draft.trim() || Boolean(pending)}>{pending === `edit:${fact.id}` ? 'Saving…' : 'Save'}</button>
          <button type="button" disabled={Boolean(pending)} onClick={() => setEditingId(null)}>Cancel</button>
        </form> : <>
          <span className="memory-fact-text">{fact.text}</span>
          <span className="memory-fact-actions">
            <button type="button" title="Edit remembered fact" aria-label="Edit remembered fact" disabled={Boolean(pending)} onClick={() => startEdit(fact)}><EditIcon /></button>
            <button type="button" className="memory-fact-delete" title="Delete remembered fact" aria-label="Delete remembered fact" disabled={Boolean(pending)} onClick={() => remove('delete-fact', fact.id)}><DeleteIcon /></button>
          </span>
        </>}
      </li>) : <li className="memory-fact-row"><span className="memory-fact-text">No saved facts yet.</span></li>}
    </ul>
    <div className="memory-section-heading"><h3>Recent actions</h3><button className="memory-export-button" type="button" title="Export recent actions" aria-label="Export recent actions" disabled={!data.recent_actions.length} onClick={() => exportSection('recent_actions')}><ExportIcon /></button></div>
    <ul className="memory-list" aria-label="Recent actions">
      {data.recent_actions.length ? data.recent_actions.map((entry) => {
        const details = entry.actions.map((action) => action.result ? `${action.tool.replaceAll('_', ' ')}: ${action.result}` : action.tool.replaceAll('_', ' ')).join('; ')
        return <li className="memory-fact-row" key={entry.id}>
          <span className="memory-fact-text">{entry.request} — {details}{entry.outcome ? ` · ${entry.outcome}` : ''}</span>
          <span className="memory-fact-actions"><button type="button" className="memory-fact-delete" title="Delete recent action" aria-label="Delete recent action" disabled={Boolean(pending)} onClick={() => remove('delete-action', entry.id)}><DeleteIcon /></button></span>
        </li>
      }) : <li className="memory-fact-row"><span className="memory-fact-text">No recent actions saved.</span></li>}
    </ul>
    <div className="sr-only" role="status" aria-live="polite">{feedback || (pending ? 'Saving memory changes…' : '')}</div>
  </>
}

export default MemoryRecords
