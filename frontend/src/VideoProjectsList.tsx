import { useEffect, useState } from 'react'

type Export = { created_by?: string; path?: string; quality_review?: unknown; subtitle_track?: string; subtitle_score?: number; subtitle_path?: string }
type Project = {
  id: string
  title?: string
  mode?: string
  status?: string
  aspect_ratio?: string
  target_duration?: number
  updated_at?: number
  active_job_id?: string
  prompt?: string
  manifest?: { resolution?: string; exports?: Export[] }
}
type ProjectListState = { projects: Project[]; canGenerate?: boolean }

export default function VideoProjectsList({ mount }: { mount: HTMLElement }) {
  const [state, setState] = useState<ProjectListState>({ projects: [] })
  useEffect(() => {
    const render = (event: Event) => {
      const next = (event as CustomEvent<ProjectListState>).detail
      if (next && Array.isArray(next.projects)) setState(next)
    }
    mount.addEventListener('tara:video-project-list-render', render)
    mount.dataset.reactVideoProjectsList = 'true'
    return () => {
      mount.removeEventListener('tara:video-project-list-render', render)
      delete mount.dataset.reactVideoProjectsList
    }
  }, [mount])
  return <>{state.projects.map(project => <ProjectRow key={project.id} project={project} canGenerate={Boolean(state.canGenerate)} />)}</>
}

function ProjectRow({ project, canGenerate }: { project: Project; canGenerate: boolean }) {
  const status = project.status || 'draft'
  const exports = project.manifest?.exports || []
  const lastExport = exports.at(-1)
  const quality = (lastExport?.quality_review || null) as Record<string, unknown> | null
  return <li data-status={status}>
    <button type="button" className="video-project-select" data-react-video-project-select="true" data-project-id={project.id} data-project-title={project.title || 'Untitled project'} data-project-mode={project.mode || 'prompt'} data-resolution={project.manifest?.resolution || '320p'} data-aspect-ratio={project.aspect_ratio || '16:9'} data-duration={String(project.target_duration || 15)} data-project-status={status} aria-pressed="false" disabled={status === 'generated' || status === 'generating'} />
    <button type="button" className="video-project-delete" data-react-video-project-delete-button="true" data-project-status={status} disabled={status === 'generating'} />
    <button type="button" className="video-project-generate" data-react-video-project-generate="true" data-project-id={project.id} data-job-id={project.active_job_id || ''} data-duration={String(project.target_duration || 15)} data-project-status={status} data-generation-enabled={String(canGenerate)} disabled={!canGenerate || status !== 'draft' || Number(project.target_duration) > 30} />
    <button type="button" className="video-project-cancel" data-react-video-project-cancel="true" data-job-id={project.active_job_id || ''} data-project-status={status} hidden />
    <small data-react-video-project-status="true" data-project-status={status} data-updated-at={String(project.updated_at || '')} data-export-path={lastExport?.path || ''} data-quality={JSON.stringify(quality)} />
    {status === 'generated' && exports.map((item, index) => item.created_by === 'external' || !item.subtitle_track ? null : <div key={`subtitle-${index}`} data-react-video-project-subtitle="true" data-project-id={project.id} data-version={String(index + 1)} data-export-index={String(index)} data-subtitle-track={item.subtitle_track} data-subtitle-score={Number.isInteger(item.subtitle_score) ? String(item.subtitle_score) : ''} data-subtitle-path={item.subtitle_path || ''} />)}
    {Array.isArray(quality?.iteration_reviews) && quality.iteration_reviews.length > 0 && <div data-react-video-project-history="true" data-reviews={JSON.stringify(quality.iteration_reviews)} />}
    <div className="video-project-delete-confirm" data-react-video-project-delete-confirm="true" data-project-title={project.title || ''} data-project-id={project.id} data-generated={String(status === 'generated')} hidden />
    {status === 'generated' && <div data-react-video-project-section-update="true" data-project-id={project.id} data-exports={JSON.stringify(exports)} />}
  </li>
}
