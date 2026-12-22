import { useEffect, useRef, useState } from 'react'

type ModelStatus = { name: string; status: string; message: string }
type ProjectStatus = { models: ModelStatus[]; hasProjects: boolean }

function readStatus(mount: HTMLElement): ProjectStatus {
  try {
    const parsed = JSON.parse(mount.dataset.projectStatus || '{}')
    return {
      models: Array.isArray(parsed.models) ? parsed.models : [],
      hasProjects: Boolean(parsed.hasProjects),
    }
  } catch { return { models: [], hasProjects: false } }
}

function useProjectStatus(mount: HTMLElement) {
  const [state, setState] = useState(() => readStatus(mount))
  useEffect(() => {
    const update = (event: Event) => {
      const detail = (event as CustomEvent<ProjectStatus>).detail
      if (detail && Array.isArray(detail.models)) setState(detail)
    }
    mount.ownerDocument.addEventListener('tara:video-project-status', update)
    return () => mount.ownerDocument.removeEventListener('tara:video-project-status', update)
  }, [mount])
  return state
}

export function VideoModelStatusList({ mount }: { mount: HTMLElement }) {
  const { models } = useProjectStatus(mount)
  return <>{models.length ? models.map((model, index) => <li key={`${model.name}-${index}`}>
    {model.name} · {model.status.replaceAll('_', ' ')}<small>{model.message}</small>
  </li>) : <li>Checking local tools…</li>}</>
}

export function VideoProjectsEmptyState({ mount }: { mount: HTMLElement }) {
  const { hasProjects } = useProjectStatus(mount)
  const pending = useRef<Promise<unknown> | null>(null)
  useEffect(() => {
    mount.hidden = hasProjects
    const load = async (event: Event) => {
      event.stopImmediatePropagation()
      const detail = (event as CustomEvent<{ resolve?: (data: unknown) => void; reject?: (error: Error) => void }>).detail
      try {
        if (!pending.current) {
          pending.current = (async () => {
            const response = await fetch('/api/video/projects', { cache: 'no-store' })
            const data = await response.json()
            if (!response.ok) throw new Error(data.error || 'Could not load video projects.')
            return data
          })().finally(() => { pending.current = null })
        }
        const data = await pending.current
        detail?.resolve?.(data)
      } catch (error) { detail?.reject?.(error instanceof Error ? error : new Error(String(error))) }
    }
    mount.ownerDocument.addEventListener('tara:video-project-list-load-request', load)
    mount.dataset.reactVideoProjectLoader = 'true'
    return () => {
      mount.ownerDocument.removeEventListener('tara:video-project-list-load-request', load)
      delete mount.dataset.reactVideoProjectLoader
    }
  }, [mount, hasProjects])
  return <><strong>No saved drafts yet</strong>Start a project in the Create tab. Your saved drafts will appear here.</>
}
