export type BinnedVideoConversation = { id: string; title: string; kind: 'video'; deleted_at: number }

export const VIDEO_CONVERSATION_BIN_KEY = 'tara.video.conversation-bin.v1'
export const VIDEO_CONVERSATION_BIN_EVENT = 'tara:video-conversation-bin-update'

export function readVideoConversationBin(storage?: Storage | null): BinnedVideoConversation[] {
  try {
    const parsed = JSON.parse(storage?.getItem(VIDEO_CONVERSATION_BIN_KEY) || '[]')
    return Array.isArray(parsed) ? parsed.filter((item): item is BinnedVideoConversation => Boolean(item?.id && item?.title)) : []
  } catch { return [] }
}

export function writeVideoConversationBin(doc: Document, items: BinnedVideoConversation[]) {
  try { doc.defaultView?.localStorage.setItem(VIDEO_CONVERSATION_BIN_KEY, JSON.stringify(items)) } catch { /* Keep this session usable if local storage is unavailable. */ }
  doc.dispatchEvent(new CustomEvent(VIDEO_CONVERSATION_BIN_EVENT, { detail: { items } }))
}
