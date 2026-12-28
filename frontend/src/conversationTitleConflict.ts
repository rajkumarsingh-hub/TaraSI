import { readVideoConversationBin } from './videoConversationBin'

export const VIDEO_LIBRARIES_KEY = 'tara.video.conversation-libraries.v1'
export const VIDEO_MEMBERSHIPS_KEY = 'tara.video.conversation-library-memberships.v1'

type Library = { id: string; name: string }

function readJSON<T>(storage: Storage | null | undefined, key: string, fallback: T): T {
  try {
    const value = storage?.getItem(key)
    return value ? JSON.parse(value) as T : fallback
  } catch { return fallback }
}

/** Ids of video conversations currently in the Bin. */
export function binnedConversationIds(storage: Storage | null | undefined): string[] {
  return readVideoConversationBin(storage).map(item => item.id)
}

/**
 * Project titles do not depend on the Bin: the Bin may hold several projects
 * with the same name (each has a unique id), and naming a library project
 * after a binned one is allowed. Title uniqueness therefore applies only to
 * conversations outside the Bin. The backend cannot see the Bin (it lives in
 * localStorage), so rename/create requests carry these ids as `binned_ids`
 * and the backend ignores those rows when checking for a conflict.
 *
 * When a binned project is restored into a library that already has a
 * project with the same name, the restored project keeps its name and the
 * existing library project is renamed to "Name (n)" with the smallest
 * available natural-number counter. A same-name project in a different
 * library (or in Chat/Storyboards) is not renamed.
 */

export function conversationTitleKey(title: string): string {
  return title.split(/\s+/).filter(Boolean).join(' ').toLocaleLowerCase()
}

/** Library a video conversation is shown in; stale memberships fall back to Recent. */
export function effectiveVideoLibraryId(
  conversationId: string,
  memberships: Record<string, string>,
  libraries: Library[],
): string {
  const libraryId = memberships[conversationId]
  return libraryId && libraryId !== 'recent' && libraries.some(library => library.id === libraryId)
    ? libraryId
    : 'recent'
}

export type RestoreRename = { id: string; fromTitle: string; toTitle: string }

type RestoreConversation = { id: string; title?: string; kind?: string }

/**
 * Renames needed before restoring `restored` from the Bin: every non-binned
 * video project in the same library with the same title is renamed to
 * "Name (n)", smallest available n >= 1. Availability is judged against
 * non-binned titles only, so a binned "Name (1)" does not consume the
 * counter. Returns [] when there is no same-library collision.
 */
export function planBinRestoreRenames(options: {
  restored: RestoreConversation
  conversations: RestoreConversation[]
  binnedIds: string[]
  memberships: Record<string, string>
  libraries: Library[]
  storyboardIds?: string[]
}): RestoreRename[] {
  const { restored, conversations, memberships, libraries } = options
  const binned = new Set(options.binnedIds)
  const storyboards = new Set(options.storyboardIds || [])
  const restoredTitle = (restored.title || '').split(/\s+/).filter(Boolean).join(' ')
  if (!restored.id || !restoredTitle) return []
  const restoredKey = conversationTitleKey(restoredTitle)
  const restoredLibrary = effectiveVideoLibraryId(restored.id, memberships, libraries)
  const active = conversations.filter(item => item.id !== restored.id && !binned.has(item.id))
  const collisions = active.filter(item =>
    item.kind === 'video'
    && !storyboards.has(item.id)
    && conversationTitleKey(item.title || '') === restoredKey
    && effectiveVideoLibraryId(item.id, memberships, libraries) === restoredLibrary)
  if (!collisions.length) return []
  const usedKeys = new Set(active.map(item => conversationTitleKey(item.title || '')))
  usedKeys.add(restoredKey)
  return collisions.map(item => {
    let counter = 1
    let candidate = ''
    do {
      const suffix = ` (${counter})`
      candidate = restoredTitle.slice(0, 80 - suffix.length).trimEnd() + suffix
      counter += 1
    } while (usedKeys.has(conversationTitleKey(candidate)))
    usedKeys.add(conversationTitleKey(candidate))
    return { id: item.id, fromTitle: item.title || restoredTitle, toTitle: candidate }
  })
}

/**
 * Where an existing conversation with a conflicting title actually lives.
 * Conflicts can only come from conversations outside the Bin, but visibility
 * still varies: a video conversation can be in Storyboards or in a named
 * video library, and a chat conversation never appears in video libraries.
 * Naming the location keeps the conflict message accurate instead of
 * pointing at a title the user cannot find in the current library.
 */
export function conversationTitleConflictLocation(
  existingId: string,
  existingKind: string | undefined,
  storage: Storage | null | undefined,
  storyboardIds: string[] = [],
): string {
  if (existingId && readVideoConversationBin(storage).some(item => item.id === existingId)) return 'the Bin'
  if (existingId && storyboardIds.includes(existingId)) return 'Storyboards'
  if (existingKind === 'video') {
    const memberships = readJSON<Record<string, string>>(storage, VIDEO_MEMBERSHIPS_KEY, {})
    const libraryId = existingId ? memberships[existingId] : undefined
    if (libraryId && libraryId !== 'recent') {
      const libraries = readJSON<Library[]>(storage, VIDEO_LIBRARIES_KEY, [])
      const library = libraries.find(item => item?.id === libraryId)
      if (library?.name) return `the “${library.name}” video library`
      // Membership points at a deleted library: the row is shown in Recent.
      return 'the Recent video library'
    }
    return 'the Recent video library'
  }
  if (existingKind === 'chat') return 'Chat conversations'
  return 'Tara'
}

export function conversationTitleConflictMessage(title: string, location: string): string {
  return `A conversation named “${title}” already exists in ${location}. Choose a different name, or open it there first.`
}

export async function resolveConversationTitleConflictMessage(
  title: string,
  existingId: string,
  existingKind: string | undefined,
  storage: Storage | null | undefined,
  fetchFn: typeof fetch = fetch,
): Promise<string> {
  let storyboardIds: string[] = []
  const inBin = Boolean(existingId && readVideoConversationBin(storage).some(item => item.id === existingId))
  if (existingId && existingKind === 'video' && !inBin) {
    try {
      const response = await fetchFn('/api/storyboard', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'summaries' }),
      })
      const data = await response.json()
      if (Array.isArray(data?.projects)) storyboardIds = data.projects.map((item: { id?: string }) => item.id).filter(Boolean)
    } catch { /* Location falls back to library/Recent wording. */ }
  }
  return conversationTitleConflictMessage(
    title,
    conversationTitleConflictLocation(existingId, existingKind, storage, storyboardIds),
  )
}
