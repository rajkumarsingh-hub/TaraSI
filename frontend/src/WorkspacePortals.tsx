import { useSyncExternalStore, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import ErrorBoundary from './ErrorBoundary'

export type WorkspaceRoot = { render: (view: ReactNode) => void; unmount: () => void }

// Keep all workspace views in one React tree, even when their slots are
// created as conversations and projects arrive.
export function createWorkspacePortals() {
  let entries: Array<{ id: number; target: Element; view: ReactNode }> = []
  let nextId = 0
  let scheduled = false
  const pendingClear = new Set<Element>()
  const listeners = new Set<() => void>()
  const notify = () => {
    if (scheduled) return
    scheduled = true
    queueMicrotask(() => {
      scheduled = false
      // Let the workspace attach its controllers to the original slots first.
      // Some views retain a native control and move it into their own layout.
      pendingClear.forEach(target => target.replaceChildren())
      pendingClear.clear()
      listeners.forEach(listener => listener())
    })
  }
  return {
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    snapshot: () => entries,
    createRoot(target: Element): WorkspaceRoot {
      const id = nextId++
      let mounted = false
      return {
        render(view) {
          if (!mounted) { pendingClear.add(target); mounted = true }
          entries = [...entries.filter(entry => entry.id !== id), { id, target, view }]
          notify()
        },
        unmount() {
          entries = entries.filter(entry => entry.id !== id)
          notify()
        },
      }
    },
  }
}

export function WorkspacePortals({ store }: { store: ReturnType<typeof createWorkspacePortals> }) {
  const entries = useSyncExternalStore(store.subscribe, store.snapshot, store.snapshot)
  // Every workspace view gets its own error boundary, so a render crash in
  // one screen shows a recoverable fallback in that slot instead of
  // unmounting the whole app. Views mounted inside a button/select/list get
  // the inline fallback (block elements would be invalid there). A healthy
  // boundary renders no DOM node of its own, so slot CSS is unaffected.
  return <>{entries.map(({ id, target, view }) => createPortal(
    <ErrorBoundary inline={Boolean(target.closest('button, select, ul, ol, [hidden]'))}>{view}</ErrorBoundary>,
    target,
    id,
  ))}</>
}
