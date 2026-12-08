import { dispatchBridgeEvent } from './bridgeEvent'

export default function NewChatButton() {
  return (
    <button type="button" id="navChat" className="new-chat" onClick={(event) => dispatchBridgeEvent(event.currentTarget.ownerDocument, 'tara:new-chat-request')}>
      <span className="nav-icon" aria-hidden="true">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
          <path d="M13.5 5H6.8A1.8 1.8 0 0 0 5 6.8v12.4A1.8 1.8 0 0 0 6.8 21h10.4a1.8 1.8 0 0 0 1.8-1.8v-6.7" />
          <path d="m11 15 1-.2L20.2 6.6a2 2 0 0 0-2.8-2.8L8.2 13l-.2 2z" />
          <path d="M14.8 6.2 18 9.4" />
        </svg>
      </span>
      New Chat
    </button>
  )
}
