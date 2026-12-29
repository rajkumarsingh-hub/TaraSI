import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import VideoProjectsList from '../../src/VideoProjectsList'
import VideoProjectSelect from '../../src/VideoProjectSelect'
import VideoProjectGenerate from '../../src/VideoProjectGenerate'
import VideoProjectCancel from '../../src/VideoProjectCancel'
import VideoFeedback from '../../src/VideoFeedback'
import VideoProjectDeleteConfirmation from '../../src/VideoProjectDeleteConfirmation'

const reply = (value: unknown, ok = true) => ({ ok, json: async () => value })
afterEach(() => { cleanup(); document.body.replaceChildren(); vi.unstubAllGlobals() })

describe('React saved video projects', () => {
  it('renders draft and generated states with their saved metadata', async () => {
    const mount = document.createElement('ul')
    document.body.append(mount)
    render(<VideoProjectsList mount={mount} />, { container: mount })
    await act(async () => mount.dispatchEvent(new CustomEvent('tara:video-project-list-render', { detail: { canGenerate: true, projects: [
      { id: 'draft', title: 'A draft', mode: 'script', target_duration: 20 },
      { id: 'ready', title: 'Finished', status: 'generated', manifest: { exports: [{ path: '/video.mp4', quality_review: { score: 91 } }] } },
    ] } })))
    expect(mount.querySelectorAll('li')).toHaveLength(2)
    expect(mount.querySelector('[data-project-id="draft"]')?.getAttribute('data-project-title')).toBe('A draft')
    expect(mount.querySelector('[data-react-video-project-generate="true"]')?.hasAttribute('disabled')).toBe(false)
    expect(mount.querySelector('[data-status="generated"] [data-react-video-project-section-update="true"]')).not.toBeNull()
    expect(mount.querySelector('[data-status="generated"] [data-react-video-project-status="true"]')?.getAttribute('data-quality')).toContain('91')
  })

  it('sends the selected project event and reflects the active row state', async () => {
    const row = document.createElement('li')
    const mount = document.createElement('button')
    mount.dataset.projectId = 'p1'; mount.dataset.projectTitle = 'Draft'; mount.setAttribute('aria-pressed', 'false')
    row.append(mount); document.body.append(row)
    const requested = vi.fn(); mount.addEventListener('tara:video-project-select', requested)
    render(<VideoProjectSelect mount={mount} />, { container: mount })
    fireEvent.click(mount)
    expect(requested).toHaveBeenCalledOnce()
    await act(async () => document.dispatchEvent(new CustomEvent('tara:video-project-selection-state', { detail: { projectId: 'p1' } })))
    expect(mount.getAttribute('aria-pressed')).toBe('true')
    expect(row.classList.contains('is-selected')).toBe(true)
    expect(screen.getByText(/Draft · Video prompt · 320p · 16:9 · 15s/)).toBeTruthy()
  })

  it('starts generation, polls the job, and reports completion', async () => {
    const row = document.createElement('li')
    const mount = document.createElement('button')
    mount.dataset.projectId = 'p1'; mount.dataset.duration = '10'; mount.dataset.generationEnabled = 'true'
    const status = document.createElement('small'); status.dataset.reactVideoProjectStatus = 'true'
    const feedback = document.createElement('div'); feedback.id = 'videoSaveFeedback'; document.body.append(feedback)
    row.append(mount, status); document.body.append(row)
    const fetch = vi.fn(async (url: string) => url === '/api/video/generate' ? reply({ job_id: 'job-1' }) : reply({ status: 'complete', output_path: '/exports/final.mp4' }))
    vi.stubGlobal('fetch', fetch)
    render(<VideoFeedback mount={feedback} />, { container: feedback })
    const refresh = vi.fn(); document.addEventListener('tara:video-projects-refresh-request', refresh)
    render(<VideoProjectGenerate mount={mount} />, { container: mount })
    fireEvent.click(screen.getByRole('button', { name: 'Generate video' }))
    await waitFor(() => expect(refresh).toHaveBeenCalledOnce())
    expect(fetch).toHaveBeenCalledWith('/api/video/generate', expect.objectContaining({ method: 'POST' }))
    await waitFor(() => expect(feedback.dataset.state).toBe('success'))
    expect(feedback.textContent).toContain('/exports/final.mp4')
    expect(status.dataset.label).toContain('Video saved:')
    // KD1: the list row shows compact status text only, no snakeline panel.
    expect(await screen.findByText(/Video generated\.|· 100%/)).toBeTruthy()
    expect(row.querySelectorAll('.video-generation-pipeline')).toHaveLength(0)
    expect(mount.disabled).toBe(false)
    document.removeEventListener('tara:video-projects-refresh-request', refresh)
  })

  it('keeps generation unavailable outside the supported duration or before setup', () => {
    const mount = document.createElement('button')
    mount.dataset.projectId = 'p2'; mount.dataset.duration = '31'; mount.dataset.generationEnabled = 'true'
    render(<VideoProjectGenerate mount={mount} />, { container: mount })
    expect(mount.disabled).toBe(true)
    expect(mount.title).toContain('up to 30 seconds')
  })

  it('cancels an active generation through the local job API', async () => {
    const row = document.createElement('li')
    const mount = document.createElement('button'); mount.dataset.jobId = 'job/1'; mount.dataset.projectStatus = 'generating'
    const status = document.createElement('small'); status.dataset.reactVideoProjectStatus = 'true'
    row.append(mount, status); document.body.append(row)
    const fetch = vi.fn(async () => reply({ status: 'cancelling' }))
    vi.stubGlobal('fetch', fetch)
    render(<VideoProjectCancel mount={mount} />, { container: mount })
    expect(mount.hidden).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Cancel generation' }))
    await waitFor(() => expect(fetch).toHaveBeenCalledWith('/api/video/jobs/job%2F1/cancel', expect.objectContaining({ method: 'POST' })))
    expect(status.dataset.label).toContain('Cancellation requested')
  })

  it('confirms project deletion and sends the chosen media-file option', async () => {
    const mount = document.createElement('div'); mount.hidden = true; document.body.append(mount)
    const deleted = vi.fn(); document.addEventListener('tara:video-project-deleted', deleted)
    const fetch = vi.fn(async () => reply({ deleted_media_files: ['/video.mp4'], kept_media_files: [] }))
    vi.stubGlobal('fetch', fetch)
    render(<VideoProjectDeleteConfirmation mount={mount} title="Finished" generated projectId="p/1" />)
    await act(async () => mount.dispatchEvent(new CustomEvent('tara:video-project-delete-open')))
    expect(mount.hidden).toBe(false)
    fireEvent.click(screen.getByRole('checkbox'))
    fireEvent.click(screen.getByRole('button', { name: 'Delete project' }))
    await waitFor(() => expect(mount.hidden).toBe(true))
    expect(fetch).toHaveBeenCalledWith('/api/video/projects/p%2F1', expect.objectContaining({ method: 'DELETE' }))
    const options = fetch.mock.calls[0]?.[1] as RequestInit
    expect(JSON.parse(String(options.body))).toEqual({ delete_media_files: true })
    expect(deleted).toHaveBeenCalledOnce()
    document.removeEventListener('tara:video-project-deleted', deleted)
  })

  it('keeps the deletion panel open and reports server errors', async () => {
    const mount = document.createElement('div'); mount.hidden = true; document.body.append(mount)
    vi.stubGlobal('fetch', vi.fn(async () => reply({ error: 'Storage is locked.' }, false)))
    render(<VideoProjectDeleteConfirmation mount={mount} title="Draft" generated={false} projectId="p2" />)
    await act(async () => mount.dispatchEvent(new CustomEvent('tara:video-project-delete-open')))
    fireEvent.click(screen.getByRole('button', { name: 'Delete draft' }))
    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('Project was not deleted. Storage is locked.'))
    expect(mount.hidden).toBe(false)
  })
})
