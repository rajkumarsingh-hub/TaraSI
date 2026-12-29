import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import VideoProjectGenerate from '../../src/VideoProjectGenerate'
import VideoProjectCancel from '../../src/VideoProjectCancel'
import PipelineQueue from '../../src/PipelineQueue'
import VideoGenerationPipeline from '../../src/VideoGenerationPipeline'

const reply = (value: unknown, ok = true) => ({ ok, json: async () => value })
afterEach(() => { cleanup(); document.body.replaceChildren(); vi.unstubAllGlobals() })

function source(name: string) {
  const path = [join(process.cwd(), 'src', name), join(process.cwd(), 'frontend/src', name)]
    .find(candidate => existsSync(candidate)) as string
  return readFileSync(path, 'utf8')
}

describe('pipeline single owner (KD1)', () => {
  it('saved-project row shows compact status text, never a snakeline panel', async () => {
    const row = document.createElement('li')
    const mount = document.createElement('button')
    mount.type = 'button'
    mount.dataset.projectId = 'p1'; mount.dataset.duration = '10'; mount.dataset.generationEnabled = 'true'
    const status = document.createElement('small'); status.dataset.reactVideoProjectStatus = 'true'
    row.append(mount, status); document.body.append(row)
    vi.stubGlobal('fetch', vi.fn(async (url: string) => url === '/api/video/generate'
      ? reply({ job_id: 'job-1' })
      : reply({
          status: 'running', progress: 'Rendering frames', progress_percent: 42,
          pipeline_steps: [
            { id: 'prepare', label: 'Prepare project', status: 'complete' },
            { id: 'render', label: 'Generate video frames', status: 'active' },
          ],
        })))
    render(<VideoProjectGenerate mount={mount} />, { container: mount })
    fireEvent.click(screen.getByRole('button', { name: 'Generate video' }))
    const compact = await screen.findByText(/Generate video frames: Rendering frames · 42%/)
    expect(compact.classList.contains('video-project-generation-status')).toBe(true)
    expect(row.querySelectorAll('.video-generation-pipeline')).toHaveLength(0)
    expect(document.querySelectorAll('.video-generation-pipeline')).toHaveLength(0)
  })

  it('queue widget is a compact count/title summary with no snakeline', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => reply({
      pipelines: [
        { job_id: 'a', kind: 'video', name: 'Story one', status: 'running' },
        { job_id: 'b', kind: 'video', name: 'Story two', status: 'queued' },
      ],
    })))
    render(<PipelineQueue />)
    const toggle = await screen.findByRole('button', { name: /Pipeline queue, 2 jobs: Story one, Story two/ })
    fireEvent.click(toggle)
    expect(screen.getByText('Story one')).toBeTruthy()
    expect(screen.getByText('Waiting for resources')).toBeTruthy()
    expect(document.querySelectorAll('.video-generation-pipeline')).toHaveLength(0)
  })

  it('New Video renders pipelines only in the Video (complete) phase, never Prompt review', () => {
    const page = source('NewVideoPage.tsx')
    const review = page.slice(page.indexOf("phase === 'review' && plan"), page.indexOf("phase === 'complete' && !comparisonStarted && generationStatus === 'idle'"))
    expect(review).not.toContain('<VideoGenerationPipeline')
    expect(review).not.toContain('<SceneProductionProgress')
    // Exactly three render sites, each behind a phase === 'complete' guard
    // (idle scene progress / running progress card / completed result are
    // mutually exclusive by generationStatus, so Video shows exactly one).
    const renderSites = page.match(/<VideoGenerationPipeline|<SceneProductionProgress/g) ?? []
    expect(renderSites).toHaveLength(3)
    expect(page).toContain("phase === 'complete' && generationStatus === 'idle' && scenePipeline && <SceneProductionProgress")
    expect(page).toContain("phase === 'complete' && generationStatus === 'complete'")
    // The other owners must not render a pipeline at all.
    expect(source('VideoProjectGenerate.tsx')).not.toMatch(/<VideoGenerationPipeline/)
    expect(source('PipelineQueue.tsx')).not.toMatch(/<VideoGenerationPipeline/)
  })

  it('pipeline renders without ResizeObserver (jsdom / older webviews)', () => {
    vi.stubGlobal('ResizeObserver', undefined)
    render(<VideoGenerationPipeline progress="Working" progressPercent={20}
      unifiedSteps={[{ id: 'render', label: 'Generate video frames', status: 'active' }]} running />)
    expect(screen.getAllByText(/Generate video frames/).length).toBeGreaterThan(0)
  })
})

describe('semantic generate/cancel buttons (F2)', () => {
  it('Generate is a real button operable from the keyboard', async () => {
    const row = document.createElement('li')
    const mount = document.createElement('button')
    mount.dataset.projectId = 'p1'; mount.dataset.duration = '10'; mount.dataset.generationEnabled = 'true'
    row.append(mount); document.body.append(row)
    const fetch = vi.fn(async () => reply({ job_id: 'job-1' }))
    vi.stubGlobal('fetch', fetch)
    render(<VideoProjectGenerate mount={mount} />, { container: mount })
    const button = screen.getByRole('button', { name: 'Generate video' })
    expect(button).toBe(mount)
    expect(mount.type).toBe('button')
    expect(mount.querySelector('span, button')).toBeNull()
    const user = userEvent.setup()
    button.focus()
    await user.keyboard('{Enter}')
    await waitFor(() => expect(fetch).toHaveBeenCalledWith('/api/video/generate', expect.objectContaining({ method: 'POST' })))
  })

  it('Cancel is a real button operable from the keyboard', async () => {
    const row = document.createElement('li')
    const mount = document.createElement('button')
    mount.dataset.jobId = 'job-1'; mount.dataset.projectStatus = 'generating'
    const status = document.createElement('small'); status.dataset.reactVideoProjectStatus = 'true'
    row.append(mount, status); document.body.append(row)
    const fetch = vi.fn(async () => reply({ status: 'cancelling' }))
    vi.stubGlobal('fetch', fetch)
    render(<VideoProjectCancel mount={mount} />, { container: mount })
    const button = screen.getByRole('button', { name: 'Cancel generation' })
    expect(button).toBe(mount)
    expect(mount.type).toBe('button')
    expect(mount.querySelector('span, button')).toBeNull()
    const user = userEvent.setup()
    button.focus()
    await user.keyboard(' ')
    await waitFor(() => expect(fetch).toHaveBeenCalledWith('/api/video/jobs/job-1/cancel', expect.objectContaining({ method: 'POST' })))
  })
})

describe('character profile tiles (KD2)', () => {
  it('image and video tiles share one --character-tile token at every width', () => {
    const css = source('character-review.css')
    expect(css).toContain('--character-tile: 170px')
    expect(css).toContain('grid-template-columns: var(--character-tile) minmax(0, 1fr) var(--character-tile)')
    expect(css).toMatch(/\.character-profile-media \{ width: var\(--character-tile\)/)
    expect(css).toMatch(/\.character-profile-video-panel \{[^}]*width: var\(--character-tile\)/)
    // <=860px: token shrinks for BOTH tiles (was image 150px vs video 170px).
    expect(css).toMatch(/@container \(max-width: 860px\) \{\s*\.character-profile-top \{ --character-tile: 150px;/)
    // <=560px: both use the token, no separate width.
    expect(css).toMatch(/@container \(max-width: 560px\) \{[^}]*--character-tile: min\(190px, 100%\)/)
    expect(css).toContain('.character-profile-media, .character-profile-video-panel { width: var(--character-tile); }')
    expect(css).not.toMatch(/\.character-profile-(media|video-panel) \{[^}]*width: 170px/)
    // Both tiles keep the 9:16 shape.
    expect(css).toMatch(/\.character-profile-media \.character-review-image \{[^}]*aspect-ratio: 9 \/ 16/)
    expect(css).toMatch(/\.character-profile-video \{[^}]*aspect-ratio: 9 \/ 16/)
  })
})
