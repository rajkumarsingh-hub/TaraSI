import { useState } from 'react'
import ConversationList from './ConversationList'
import UnsavedVideoProjectList from './UnsavedVideoProjectList'
import VideoSidebarNav from './VideoSidebarNav'
import { VideoConversationLabel, UnsavedProjectsLabel } from './VideoSidebarSectionLabel'

type ConversationState = { conversations: Array<{ id: string; title?: string; kind?: string }>; activeId: string; workingIds: string[] }
type DraftState = { drafts: Array<{ id: string; title: string }>; activeId: string }
type Props = { mount: HTMLElement }

function readJSON<T>(value: string | undefined, fallback: T): T {
  try { return value ? JSON.parse(value) as T : fallback } catch { return fallback }
}

export default function VideoSidebarContent({ mount }: Props) {
  const [initial] = useState(() => {
    const doc = mount.ownerDocument
    const conversations = readJSON<ConversationState>(doc.getElementById('videoConversationList')?.dataset.conversationState, { conversations: [], activeId: '', workingIds: [] })
    const drafts = readJSON<DraftState>(doc.getElementById('unsavedVideoProjectList')?.dataset.projectState, { drafts: [], activeId: '' })
    return { conversations, drafts }
  })
  const [draftList, setDraftList] = useState<HTMLDivElement | null>(null)
  const [conversationList, setConversationList] = useState<HTMLDivElement | null>(null)

  return <>
    <nav className="primary-nav video-sidebar-actions" aria-label="Video studio navigation"><VideoSidebarNav mount={mount} /></nav>
    <div className="side-label video-conversation-label" id="unsavedProjectsLabelMount" hidden={!initial.drafts.drafts.length}><UnsavedProjectsLabel /></div>
    <div ref={setDraftList} className="conversation-list" id="unsavedVideoProjectList" role="list" aria-label="Unsaved video projects" data-project-state={JSON.stringify(initial.drafts)} />
    {draftList && <UnsavedVideoProjectList mount={draftList} />}
    <div className="side-label video-conversation-label" id="videoConversationLabelMount" hidden={!initial.conversations.conversations.length}><VideoConversationLabel /></div>
    <div ref={setConversationList} className="conversation-list" id="videoConversationList" role="list" aria-label="Video conversations" data-conversation-state={JSON.stringify(initial.conversations)} />
    {conversationList && <ConversationList mount={conversationList} />}
  </>
}
