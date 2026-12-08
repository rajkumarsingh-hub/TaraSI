import { useEffect, useState, type FormEvent } from 'react'

type Props = { mount: HTMLElement }

function MemoryComposer({ mount }: Props) {
  const [fact, setFact] = useState('')
  const [saving, setSaving] = useState(false)
  const [feedback, setFeedback] = useState('')

  useEffect(() => {
    const result = (event: Event) => {
      const detail = (event as CustomEvent<{ ok: boolean; message?: string }>).detail
      setSaving(false)
      setFeedback(detail?.message || '')
      if (detail?.ok) setFact('')
    }
    mount.addEventListener('tara:memory-add-result', result)
    return () => mount.removeEventListener('tara:memory-add-result', result)
  }, [mount])

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const value = fact.trim()
    if (!value || saving) return
    setSaving(true)
    setFeedback('')
    const EventConstructor = mount.ownerDocument.defaultView?.CustomEvent || CustomEvent
    mount.dispatchEvent(new EventConstructor('tara:memory-add', { detail: { fact: value } }))
  }

  return <>
    <div className="local-sub">Saved on this Mac. Teach Tara a fact here, or ask her in chat to remember it.</div>
    <form className="memory-form" onSubmit={submit}>
      <input value={fact} onChange={(event) => setFact(event.target.value)} maxLength={2000} placeholder="A fact Tara should remember…" aria-label="A fact Tara should remember" disabled={saving} />
      <button type="submit" disabled={saving || !fact.trim()}>{saving ? 'Saving…' : 'Save'}</button>
    </form>
    <div role="status" aria-live="polite">{feedback}</div>
  </>
}

export default MemoryComposer
