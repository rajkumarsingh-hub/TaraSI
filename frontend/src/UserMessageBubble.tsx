import { useEffect, useState, type FormEvent } from 'react'

type Props = { mount: HTMLElement; initialText: string }

function UserMessageBubble({ mount, initialText }: Props) {
  const [text, setText] = useState(() => mount.dataset.messageText ?? initialText)
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState('')
  const [feedback, setFeedback] = useState('')

  useEffect(() => {
    const setMessage = (event: Event) => {
      const value = (event as CustomEvent<{ text: string }>).detail?.text
      if (typeof value === 'string') {
        setText(value)
        setEditing(false)
        setFeedback('')
      }
    }
    const beginEdit = () => {
      setDraft(mount.dataset.messageText ?? text)
      setFeedback('')
      setEditing(true)
    }
    const accepted = (event: Event) => {
      const value = (event as CustomEvent<{ text: string }>).detail?.text
      if (typeof value === 'string') setText(value)
      setEditing(false)
      setFeedback('')
    }
    const rejected = (event: Event) => {
      const message = (event as CustomEvent<{ message: string }>).detail?.message
      setFeedback(message || 'This request can’t be edited right now.')
    }
    mount.addEventListener('tara:user-message-text', setMessage)
    mount.addEventListener('tara:user-message-edit-open', beginEdit)
    mount.addEventListener('tara:user-message-edit-accepted', accepted)
    mount.addEventListener('tara:user-message-edit-rejected', rejected)
    return () => {
      mount.removeEventListener('tara:user-message-text', setMessage)
      mount.removeEventListener('tara:user-message-edit-open', beginEdit)
      mount.removeEventListener('tara:user-message-edit-accepted', accepted)
      mount.removeEventListener('tara:user-message-edit-rejected', rejected)
    }
  }, [mount, text])

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const revised = draft.trim()
    if (!revised) {
      setFeedback('Enter a request before saving.')
      return
    }
    if (revised === text) {
      setEditing(false)
      setFeedback('')
      return
    }
    const EventConstructor = mount.ownerDocument.defaultView?.CustomEvent || CustomEvent
    mount.dispatchEvent(new EventConstructor('tara:user-message-edit-submit', { detail: { text: revised } }))
  }

  return editing ? <form className="message-edit-box" onSubmit={submit}>
    <textarea autoFocus value={draft} onChange={(event) => setDraft(event.target.value)} onFocus={(event) => event.currentTarget.setSelectionRange(event.currentTarget.value.length, event.currentTarget.value.length)} aria-label="Edit your request" />
    <div className="message-edit-actions">
      <button type="button" onClick={() => { setEditing(false); setFeedback('') }}>Cancel</button>
      <button type="submit" className="edit-save">Save and send</button>
    </div>
    {feedback && <div role="status" aria-live="polite">{feedback}</div>}
  </form> : <span>{text}</span>
}

export default UserMessageBubble
