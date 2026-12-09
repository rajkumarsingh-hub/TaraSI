import { ConversationListMount } from './ConversationList'
import ConversationSectionLabel from './ConversationSectionLabel'
import NewChatButton from './NewChatButton'

type ConversationState = { conversations: Array<{ id: string; title?: string; kind?: string; message_count?: number }>; activeId: string; workingIds: string[] }

export default function ChatSidebarContent({ initialState }: { initialState: ConversationState }) {
  return <>
    <nav className="primary-nav" aria-label="Chat navigation"><NewChatButton /></nav>
    <div className="side-label"><ConversationSectionLabel /></div>
    <ConversationListMount id="conversationList" ariaLabel="Conversations" initialState={initialState} />
  </>
}
