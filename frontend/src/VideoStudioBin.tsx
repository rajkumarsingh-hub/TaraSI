import { useEffect, useState, type MouseEvent } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'
import { requestConfirmation } from './confirmRequest'
import { downloadMediaFile } from './useMediaObjectUrl'
import { isTauriRuntime } from './isTauriRuntime'
import { readVideoConversationBin, writeVideoConversationBin, VIDEO_CONVERSATION_BIN_EVENT, type BinnedVideoConversation } from './videoConversationBin'
import { planBinRestoreRenames, VIDEO_LIBRARIES_KEY, VIDEO_MEMBERSHIPS_KEY } from './conversationTitleConflict'

type BinItem = {
  id: string
  _type: 'Image' | 'Video' | 'Character' | 'Video conversation' | 'Storyboard asset'
  kind?: 'image' | 'video'
  filename?: string
  name?: string
  url?: string
  deleted_at?: number
}

function readItems(mount: HTMLElement): BinItem[] {
  try { const parsed = JSON.parse(mount.dataset.items || '[]'); return Array.isArray(parsed) ? parsed : [] } catch { return [] }
}

async function permanentlyDeleteBinItem(doc: Document, item: BinItem) {
  const url = item._type === 'Video conversation' ? `/api/conversations/${encodeURIComponent(item.id)}`
    : item._type === 'Storyboard asset' ? '/api/storyboard'
    : item._type === 'Character' ? `/api/video/characters/bin/${encodeURIComponent(item.id)}`
    : `/api/media/${encodeURIComponent(item.id)}`
  const body = item._type === 'Video conversation' ? { title: item.name || 'Video conversation' }
    : item._type === 'Storyboard asset' ? { action: 'asset_delete', key: item.id } : undefined
  const response = await fetch(url, { method: item._type === 'Storyboard asset' ? 'POST' : 'DELETE',
    ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}) })
  const result = await response.json()
  if (!response.ok) throw new Error(result.error || 'Could not permanently delete this item.')
  if (item._type === 'Video conversation') {
    writeVideoConversationBin(doc, readVideoConversationBin(doc.defaultView?.localStorage).filter(entry => entry.id !== item.id))
    dispatchBridgeEvent(doc, 'tara:conversation-deleted', { id: item.id, wasActive: false, title: item.name || 'Video conversation' })
  }
}

export default function VideoStudioBin({ mount }: { mount: HTMLElement }) {
  const [items, setItems] = useState<BinItem[]>(() => [...readItems(mount), ...readVideoConversationBin(mount.ownerDocument.defaultView?.localStorage).map(item => ({ ...item, _type: 'Video conversation' as const, name: item.title }))])
  const [pending, setPending] = useState('')
  useEffect(() => {
    const doc = mount.ownerDocument
    const publish = () => dispatchBridgeEvent(doc, 'tara:studio-bin-state', { count: items.length, busy: Boolean(pending) })
    const empty = async () => {
      if (pending || !items.length) return
      if (!await requestConfirmation(doc, `Empty the Temporary Bin (${items.length} items)?`, 'All items will be permanently deleted. This cannot be undone.')) return
      setPending('empty-bin')
      const removed = new Set<string>()
      const failures: string[] = []
      for (const item of items) {
        try {
          await permanentlyDeleteBinItem(doc, item)
          removed.add(`${item._type}-${item.id}`)
        } catch (error) {
          failures.push(`${item.name || item.filename || item.id}: ${error instanceof Error ? error.message : String(error)}`)
        }
      }
      setItems(current => current.filter(item => !removed.has(`${item._type}-${item.id}`)))
      setPending('')
      dispatchBridgeEvent(doc, 'tara:studio-bin-refresh-request')
      dispatchBridgeEvent(doc.getElementById('toast') || mount, 'tara:toast-show', { message: failures.length
        ? `Deleted ${removed.size} items. ${failures.length} could not be deleted: ${failures.join('; ')}`
        : `Temporary Bin emptied (${removed.size} items).` })
    }
    doc.addEventListener('tara:studio-bin-state-request', publish)
    doc.addEventListener('tara:studio-bin-empty-request', empty)
    publish()
    return () => { doc.removeEventListener('tara:studio-bin-state-request', publish); doc.removeEventListener('tara:studio-bin-empty-request', empty) }
  }, [mount, items, pending])
  useEffect(() => {
    const update = (event: Event) => {
      const next = (event as CustomEvent<{ items?: BinItem[] }>).detail?.items
      if (Array.isArray(next)) setItems(next)
    }
    mount.addEventListener('tara:studio-bin-update', update)
    const updateConversations = (event: Event) => {
      const conversations = (event as CustomEvent<{ items?: BinnedVideoConversation[] }>).detail?.items
      if (Array.isArray(conversations)) setItems(current => [...current.filter(item => item._type !== 'Video conversation'), ...conversations.map(item => ({ ...item, _type: 'Video conversation' as const, name: item.title }))])
    }
    mount.ownerDocument.addEventListener(VIDEO_CONVERSATION_BIN_EVENT, updateConversations)
    return () => { mount.removeEventListener('tara:studio-bin-update', update); mount.ownerDocument.removeEventListener(VIDEO_CONVERSATION_BIN_EVENT, updateConversations) }
  }, [mount])

  useEffect(() => {
    const load = async () => {
      try {
        const [mediaResponse, characterResponse, storyboardResponse] = await Promise.all([
          fetch('/api/media?kind=bin', { cache: 'no-store' }),
          fetch('/api/video/characters/bin', { cache: 'no-store' }),
          fetch('/api/storyboard', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'asset_bin' }) }),
        ])
        const [media, characters, storyboard] = await Promise.all([mediaResponse.json(), characterResponse.json(), storyboardResponse.json()])
        if (!mediaResponse.ok) throw new Error(media.error || 'Could not load Temporary Bin.')
        if (!characterResponse.ok) throw new Error(characters.error || 'Could not load deleted characters.')
        if (!storyboardResponse.ok) throw new Error(storyboard.error || 'Could not load deleted storyboard assets.')
        const next: BinItem[] = [
          ...(media.items || []).map((item: Omit<BinItem, '_type'>) => ({ ...item, _type: item.kind === 'image' ? 'Image' as const : 'Video' as const })),
          ...(characters.characters || []).map((item: Omit<BinItem, '_type'>) => ({ ...item, _type: 'Character' as const })),
          ...(storyboard.assets || []).map((item: Omit<BinItem, '_type'>) => ({ ...item, _type: 'Storyboard asset' as const })),
        ]
        mount.dataset.items = JSON.stringify(next)
        setItems([...next, ...readVideoConversationBin(mount.ownerDocument.defaultView?.localStorage).map(item => ({ ...item, _type: 'Video conversation' as const, name: item.title }))])
      } catch (error) {
        dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: error instanceof Error ? error.message : 'Could not load Temporary Bin.' })
      }
    }
    const onOpen = (event: Event) => {
      const detail = (event as CustomEvent<{ view?: string; section?: string }>).detail
      if (detail?.view === 'library' && detail.section === 'bin') void load()
    }
    const onRefresh = () => void load()
    mount.ownerDocument.addEventListener('tara:open-video-studio', onOpen)
    mount.ownerDocument.addEventListener('tara:studio-bin-refresh-request', onRefresh)
    return () => {
      mount.ownerDocument.removeEventListener('tara:open-video-studio', onOpen)
      mount.ownerDocument.removeEventListener('tara:studio-bin-refresh-request', onRefresh)
    }
  }, [mount])

  const action = async (name: string, item: BinItem) => {
    if (item._type === 'Video conversation') {
      const conversations = readVideoConversationBin(mount.ownerDocument.defaultView?.localStorage)
      if (name === 'restore') {
        if (pending) return
        setPending(`Video conversation-${item.id}`)
        try {
          const doc = mount.ownerDocument
          const storage = doc.defaultView?.localStorage
          const readStored = <T,>(key: string, fallback: T): T => {
            try { const value = storage?.getItem(key); return value ? JSON.parse(value) as T : fallback } catch { return fallback }
          }
          const [listResponse, storyboardResponse] = await Promise.all([
            fetch('/api/conversations', { cache: 'no-store' }),
            fetch('/api/storyboard', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'summaries' }) }).catch(() => null),
          ])
          const list = await listResponse.json()
          if (!listResponse.ok) throw new Error(list.error || 'Could not load conversations before restoring.')
          const storyboard = storyboardResponse ? await storyboardResponse.json().catch(() => ({})) : {}
          const all = (Array.isArray(list.conversations) ? list.conversations : []) as Array<{ id: string; title?: string; kind?: string }>
          const restored = all.find(conversation => conversation.id === item.id)
            || { id: item.id, title: item.name || 'Video conversation', kind: 'video' }
          // The restored project keeps its name. A same-name project already
          // in the same library is renamed to "Name (n)" first; a same-name
          // project in another library is left alone.
          const renames = planBinRestoreRenames({
            restored,
            conversations: all,
            binnedIds: conversations.map(conversation => conversation.id),
            memberships: readStored<Record<string, string>>(VIDEO_MEMBERSHIPS_KEY, {}),
            libraries: readStored<Array<{ id: string; name: string }>>(VIDEO_LIBRARIES_KEY, []),
            storyboardIds: Array.isArray(storyboard.projects) ? storyboard.projects.map((project: { id?: string }) => project.id).filter(Boolean) : [],
          })
          for (const rename of renames) {
            const response = await fetch('/api/conversations/rename', {
              method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ id: rename.id, title: rename.toTitle, binned_ids: conversations.map(conversation => conversation.id) }),
            })
            const result = await response.json()
            if (!response.ok) throw new Error(result.error || `Could not rename the existing “${rename.fromTitle}” before restoring.`)
            dispatchBridgeEvent(doc, 'tara:conversation-renamed', { id: rename.id, title: result.conversation?.title || rename.toTitle, kind: 'video', active: false })
          }
          writeVideoConversationBin(doc, conversations.filter(conversation => conversation.id !== item.id))
          setItems(current => current.filter(entry => entry.id !== item.id || entry._type !== 'Video conversation'))
          dispatchBridgeEvent(doc, 'tara:conversation-list-load-request', {})
          dispatchBridgeEvent(doc.getElementById('toast') || mount, 'tara:toast-show', { message: renames.length
            ? `“${restored.title || item.name || 'Video conversation'}” restored to its library. The existing project with that name was renamed to ${renames.map(rename => `“${rename.toTitle}”`).join(', ')}.`
            : `${item.name || 'Video conversation'} restored to its library.` })
        } catch (error) {
          dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: error instanceof Error ? error.message : String(error) })
        } finally { setPending('') }
        return
      }
      if (name === 'delete') {
        if (!await requestConfirmation(mount.ownerDocument, `Permanently delete “${item.name || 'Video conversation'}”?`, 'This cannot be undone.')) return
        setPending(`Video conversation-${item.id}`)
        try {
          const response = await fetch(`/api/conversations/${encodeURIComponent(item.id)}`, { method: 'DELETE', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title: item.name || 'Video conversation' }) })
          const result = await response.json()
          if (!response.ok) throw new Error(result.error || 'Could not permanently delete the conversation.')
          writeVideoConversationBin(mount.ownerDocument, conversations.filter(conversation => conversation.id !== item.id))
          setItems(current => current.filter(entry => entry.id !== item.id || entry._type !== 'Video conversation'))
          dispatchBridgeEvent(mount.ownerDocument, 'tara:conversation-deleted', { id: item.id, wasActive: false, title: item.name || 'Video conversation' })
          dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: `Permanently deleted “${item.name || 'Video conversation'}”.` })
        } catch (error) {
          dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: error instanceof Error ? error.message : String(error) })
        } finally { setPending('') }
        return
      }
    }
    if (name === 'download' && item._type === 'Character') {
      const blob = new Blob([JSON.stringify(item, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const link = mount.ownerDocument.createElement('a')
      link.href = url
      link.download = `${String(item.name || 'character').replace(/[^a-z0-9_-]+/gi, '_')}.json`
      link.click()
      mount.ownerDocument.defaultView?.setTimeout(() => URL.revokeObjectURL(url), 1000)
      return
    }
    if (pending) return
    if (name === 'delete' && !await requestConfirmation(mount.ownerDocument, `Permanently delete ${item.name || item.filename}?`, 'This cannot be undone.')) return
    setPending(`${item._type}-${item.id}`)
    try {
      const url = item._type === 'Storyboard asset' ? '/api/storyboard' : item._type === 'Character'
        ? name === 'restore' ? '/api/video/characters/restore' : `/api/video/characters/bin/${encodeURIComponent(item.id)}`
        : name === 'restore' ? `/api/media/${encodeURIComponent(item.id)}/restore` : `/api/media/${encodeURIComponent(item.id)}`
      const response = await fetch(url, {
        method: item._type === 'Storyboard asset' || name === 'restore' ? 'POST' : 'DELETE',
        ...(item._type === 'Storyboard asset' ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: name === 'restore' ? 'asset_restore' : 'asset_delete', key: item.id }) }
          : item._type === 'Character' && name === 'restore' ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: item.id }) } : {}),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not update Temporary Bin.')
      setItems(current => current.filter(entry => !(entry.id === item.id && entry._type === item._type)))
      dispatchBridgeEvent(mount.ownerDocument, 'tara:studio-bin-refresh-request')
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: name === 'restore' ? `${item.name || item.filename} restored.` : `${item.name || item.filename} permanently deleted.` })
    } catch (error) {
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: error instanceof Error ? error.message : String(error) })
    } finally { setPending('') }
  }

  if (!items.length) return <p className="studio-library-empty">The Temporary Bin is empty.</p>
  return <>{items.map((item) => <BinEntry key={`${item._type}-${item.id}`} item={item} pending={Boolean(pending)} onAction={(name) => action(name, item)} />)}</>
}

function BinEntry({ item, pending, onAction }: { item: BinItem; pending: boolean; onAction: (name: string) => void }) {
  const label = item.filename || item.name || 'Unnamed item'
  const download = (event: MouseEvent<HTMLElement>) => {
    if (!isTauriRuntime() || !item.url) return
    event.preventDefault()
    const doc = event.currentTarget.ownerDocument
    const source = `${item.url}${item.url.includes('?') ? '&' : '?'}download=1`
    void downloadMediaFile(doc, source, item.filename).catch(error => {
      dispatchBridgeEvent(doc.getElementById('toast') || doc, 'tara:toast-show', { message: error instanceof Error ? error.message : String(error) })
    })
  }
  return <div className="studio-bin-item">
    <div>{label}<small>{item._type} · moved {new Date((item.deleted_at || 0) * 1000).toLocaleString()}</small></div>
    <div className="studio-bin-actions">
      {item._type === 'Video conversation' || item._type === 'Storyboard asset'
        ? null
        : item._type === 'Character'
        ? <button type="button" onClick={() => onAction('download')}>Download JSON</button>
        : isTauriRuntime()
          ? <button type="button" onClick={download}>Download</button>
          : <a href={`${item.url}${item.url?.includes('?') ? '&' : '?'}download=1`} download={item.filename}>Download</a>}
      <button type="button" disabled={pending} onClick={() => onAction('restore')}>Restore</button>
      <button type="button" disabled={pending} onClick={() => onAction('delete')}>Delete permanently</button>
    </div>
  </div>
}
