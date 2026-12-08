import { useState } from 'react'
import ConversationList from './ConversationList'
import ConversationSectionLabel from './ConversationSectionLabel'
import NewChatButton from './NewChatButton'

type Props = { mount: HTMLElement }
type ConversationState = { conversations: Array<{ id: string; title?: string; kind?: string; message_count?: number; _workingPlaceholder?: boolean }>; activeId: string; workingIds: string[] }

function readInitialState(mount: HTMLElement): ConversationState {
  try {
    const raw = mount.ownerDocument.getElementById('conversationList')?.dataset.conversationState
    const state = JSON.parse(raw || '{}')
    if (Array.isArray(state.conversations) && Array.isArray(state.workingIds)) return state
  } catch { /* the conversation controller publishes its state after startup */ }
  return { conversations: [], activeId: '', workingIds: [] }
}

export default function ChatSidebarContent({ mount }: Props) {
  const [initialState] = useState(() => readInitialState(mount))
  const [listMount, setListMount] = useState<HTMLDivElement | null>(null)

  return <>
    <nav className="primary-nav" aria-label="Chat navigation"><NewChatButton /></nav>
    <div className="side-label"><ConversationSectionLabel /></div>
    <div ref={setListMount} className="conversation-list" id="conversationList" role="list" aria-label="Conversations" data-conversation-state={JSON.stringify(initialState)} />
    {listMount && <ConversationList mount={listMount} />}
  </>
}
