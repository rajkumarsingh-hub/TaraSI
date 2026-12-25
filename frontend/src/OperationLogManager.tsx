import { useCallback, useEffect, useMemo, useState } from 'react'

type Entry = { id: string; timestamp: string; activity: string; item_id: string; item_name: string; event: string; status?: string; operation?: string; stage?: string; progress_percent?: number; failure_detail?: string; error?: string }
export default function OperationLogManager() {
  const [events, setEvents] = useState<Entry[]>([])
  const [bytes, setBytes] = useState(0)
  const [activity, setActivity] = useState('')
  const [item, setItem] = useState('')
  const [notice, setNotice] = useState('')
  const refresh = useCallback(async () => {
    const response = await fetch('/api/operation-log', { cache: 'no-store' })
    if (!response.ok) throw new Error('Could not load Tara’s operation log.')
    const data = await response.json(); setEvents(data.events || []); setBytes(data.bytes || 0)
  }, [])
  useEffect(() => { void refresh().catch(error => setNotice(error.message)); const timer = window.setInterval(() => void refresh().catch(() => undefined), 3000); return () => window.clearInterval(timer) }, [refresh])
  useEffect(() => {
    const open = (event: Event) => {
      const detail = (event as CustomEvent<{ itemId?: string; activity?: string }>).detail || {}
      setActivity(detail.activity || '')
      setItem(detail.itemId || '')
    }
    document.addEventListener('tara:open-operation-log', open)
    return () => document.removeEventListener('tara:open-operation-log', open)
  }, [])
  const activities = useMemo(() => [...new Set(events.map(row => row.activity))].sort(), [events])
  const items = useMemo(() => [...new Map(events.filter(row => !activity || row.activity === activity).map(row => [row.item_id, row.item_name])).entries()], [events, activity])
  const visible = events.filter(row => (!activity || row.activity === activity) && (!item || row.item_id === item)).slice().reverse()
  const remove = async (scope: { event_id?: string; item_id?: string; activity?: string; all?: boolean }, label: string) => {
    const query = new URLSearchParams(Object.entries(scope).filter(([, value]) => value).map(([key, value]) => [key, String(value)]))
    const response = await fetch(`/api/operation-log?${query}`, { method: 'DELETE' }); const data = await response.json()
    if (!response.ok) throw new Error(data.error || 'Could not delete logs.')
    setNotice(`Deleted ${data.deleted} log ${data.deleted === 1 ? 'entry' : 'entries'} (${label}).`); await refresh()
  }
  const exportRows = (selected: Entry[], scope: string) => {
    const blob = new Blob([selected.map(row => JSON.stringify(row)).join('\n') + (selected.length ? '\n' : '')], { type: 'application/x-ndjson' })
    const url = URL.createObjectURL(blob); const link = document.createElement('a'); link.href = url; link.download = `tara-operation-log-${scope}.ndjson`; link.click(); URL.revokeObjectURL(url)
  }
  return <section className="operation-log-manager">
    <div data-react-settings-heading="true" data-title="Operation log" data-description="One persistent history for image, character image, video, and character video activity. Progress samples update in place; stage changes and outcomes remain visible."></div>
    <p className="settings-note">Storage: {(bytes / 1024).toFixed(1)} KB · {events.length} entries</p>
    <div className="operation-log-controls"><label>Activity <select value={activity} onChange={e => { setActivity(e.target.value); setItem('') }}><option value="">All activities</option>{activities.map(value => <option key={value}>{value}</option>)}</select></label><label>Item <select value={item} onChange={e => setItem(e.target.value)}><option value="">All items</option>{items.map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select></label><button type="button" onClick={() => exportRows(visible, item ? 'selected-item' : activity ? 'selected-activity' : 'all')}>{item ? 'Export item logs' : activity ? 'Export activity logs' : 'Export complete log'}</button><button type="button" onClick={() => void remove(item ? { item_id: item } : activity ? { activity } : { all: true }, item ? 'selected item' : activity ? 'selected activity' : 'all activity').catch(e => setNotice(e.message))}>{item ? 'Delete item logs' : activity ? 'Delete activity logs' : 'Clear all logs'}</button></div>
    {notice && <p role="status" className="settings-note">{notice}</p>}
    <ol className="operation-log-manager-list">{visible.map(row => <li key={row.id}><time>{new Date(row.timestamp).toLocaleString()}</time><strong>{row.item_name} · {row.operation || row.event.replaceAll('_', ' ')}</strong><span>{row.activity}{row.stage ? ` · ${row.stage}` : ''}{row.status ? ` · ${row.status}` : ''}{row.progress_percent != null ? ` · ${Math.round(row.progress_percent)}%` : ''}{row.failure_detail || row.error ? ` · ${row.failure_detail || row.error}` : ''}</span><button type="button" onClick={() => exportRows([row], `event-${row.id.slice(0, 8)}`)}>Export event</button><button type="button" aria-label={`Delete ${row.event} log`} onClick={() => void remove({ event_id: row.id }, 'one event').catch(e => setNotice(e.message))}>Delete event</button></li>)}</ol>
    {!visible.length && <p className="settings-note">No operation log entries match this filter.</p>}
  </section>
}
