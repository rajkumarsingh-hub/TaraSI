import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import VideoSidebarNav from '../../src/VideoSidebarNav'
import { VideoCharacterDetails, VideoCharacterEditor } from '../../src/VideoCharacterScreens'
import VideoStudioBin from '../../src/VideoStudioBin'
import VideoStudioSectionHeading from '../../src/VideoStudioSectionHeading'
import VideoMediaGroup from '../../src/VideoMediaGroup'
import { writeVideoConversationBin } from '../../src/videoConversationBin'

const character = { id: 'c1', name: 'Mina', description: 'Inventor', reference_images: ['old-image'], reference_video: 'old-video' }
const reply = (value: unknown, ok = true) => ({ ok, json: async () => value })
function mount(id: string) {
  const element = document.createElement('div')
  element.id = id
  document.body.append(element)
  return element
}
afterEach(() => {
  cleanup()
  document.body.replaceChildren()
  window.localStorage.clear()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('studio navigation and recovery', () => {
  it('keeps the Bin control without repeating the workspace heading or description', () => {
    const root = mount('studioBinHeadingMount')
    root.dataset.title = 'Temporary Bin'
    root.dataset.subtitle = 'Restore items to their library or permanently delete them.'
    render(<VideoStudioSectionHeading mount={root} />, { container: root })
    expect(screen.getByRole('button', { name: 'Empty Bin' })).toBeTruthy()
    expect(screen.queryByRole('heading', { name: 'Temporary Bin' })).toBeNull()
    expect(screen.queryByText('Restore items to their library or permanently delete them.')).toBeNull()
  })

  it('omits repeated Video Studio panel titles while retaining meaningful group headings', () => {
    const root = mount('studioVideosHeadingMount')
    root.dataset.title = 'Videos'
    const { rerender } = render(<VideoStudioSectionHeading mount={root} />, { container: root })
    expect(root.textContent).toBe('')
    root.dataset.headingTag = 'h3'
    root.dataset.title = 'Uploaded'
    rerender(<VideoStudioSectionHeading mount={root} />)
    expect(screen.getByRole('heading', { name: 'Uploaded', level: 3 })).toBeTruthy()
  })

  it('updates library panels, headings and category navigation', () => {
    const nav = mount('nav')
    const images = mount('studioImagesContent')
    const videos = mount('studioVideosContent')
    const characters = mount('studioCharactersContent')
    const bin = mount('studioBinContent')
    const detail = mount('videoCharacterDetailsContent')
    const form = mount('videoCharacterFormContent')
    const title = mount('workspaceTitle')
    mount('workspaceSubtitle')
    const heading = vi.fn(); title.addEventListener('tara:workspace-title', heading)
    render(<VideoSidebarNav mount={nav} />, { container: nav })
    fireEvent.click(screen.getByRole('button', { name: 'Videos' }))
    expect(videos.hidden).toBe(false)
    expect([images.hidden, characters.hidden, bin.hidden, detail.hidden, form.hidden]).toEqual([true, true, true, true, true])
    expect(heading).toHaveBeenCalledWith(expect.objectContaining({ detail: { text: 'Video Studio - Videos' } }))
    fireEvent.click(screen.getByRole('button', { name: 'Characters' }))
    expect(characters.hidden).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'New Video' }))
    expect(document.getElementById('videoSidebarNewVideo')?.getAttribute('aria-current')).toBe('page')
    fireEvent.click(screen.getByRole('button', { name: 'Studio Settings' }))
    act(() => document.dispatchEvent(new CustomEvent('tara:open-video-studio', { detail: { view: 'library', section: 'bin' } })))
    expect(bin.hidden).toBe(false)
    act(() => document.dispatchEvent(new CustomEvent('tara:open-video-studio', { detail: { view: 'library', section: 'invalid' } })))
    expect(bin.hidden).toBe(false)
  })

  it('generates a character and handles a failed generation', async () => {
    const root = mount('details')
    const calls: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      calls.push(url)
      if (url.endsWith('/generate')) return reply({ job_id: 'job' })
      if (url.includes('/jobs/')) return reply({ status: 'complete', progress: 'Done', progress_percent: 100, pipeline_steps: [] })
      return reply({ characters: [character] })
    }))
    render(<VideoCharacterDetails mount={root} />, { container: root })
    act(() => root.dispatchEvent(new CustomEvent('tara:video-character-display', { detail: { character } })))
    fireEvent.click(screen.getByRole('button', { name: 'Generate video' }))
    await waitFor(() => expect([...document.querySelectorAll('.video-feedback')].some(el => el.textContent === 'Character video generated.')).toBe(true), { timeout: 3000 })
    expect(calls).toContain('/api/video/jobs/job')
    vi.stubGlobal('fetch', vi.fn(async () => reply({ error: 'Model unavailable' }, false)))
    fireEvent.click(screen.getByRole('button', { name: 'Generate video' }))
    await waitFor(() => expect([...document.querySelectorAll('.video-feedback')].some(el => el.textContent?.includes('Model unavailable'))).toBe(true))
  })

  it('cleans up newly uploaded references on cancel and keeps existing references', async () => {
    const editor = mount('videoCharacterEditorMount')
    const details = mount('videoCharacterDetailsMount')
    const calls: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      calls.push(url)
      if (url === '/api/media/upload') return reply({ media: { id: 'new-image' } })
      return reply({ voices: [] })
    }))
    render(<VideoCharacterEditor mount={editor} />, { container: editor })
    act(() => editor.dispatchEvent(new CustomEvent('tara:video-character-editor-setup', { detail: { character } })))
    fireEvent.click(screen.getByRole('button', { name: 'Remove character video' }))
    fireEvent.click(screen.getByRole('button', { name: 'Remove character image 1' }))
    const inputs = editor.querySelectorAll<HTMLInputElement>('input[type=file]')
    fireEvent.change(inputs[0], { target: { files: [new File(['image'], 'ref.png', { type: 'image/png' })] } })
    await screen.findByRole('button', { name: 'Replace character image 1' })
    const displayed = vi.fn(); details.addEventListener('tara:video-character-display', displayed)
    fireEvent.click(screen.getByRole('button', { name: '← Cancel' }))
    expect(calls).toContain('/api/media/new-image/trash')
    expect(calls).not.toContain('/api/media/old-image/trash')
    expect(calls).not.toContain('/api/media/old-video/trash')
    expect(displayed).toHaveBeenCalledOnce()
  })

  it('reports upload errors and preserves the editor', async () => {
    const editor = mount('editor')
    vi.stubGlobal('fetch', vi.fn(async (url: string) => url === '/api/media/upload' ? reply({ error: 'Invalid image' }, false) : reply({})))
    render(<VideoCharacterEditor mount={editor} />, { container: editor })
    const input = editor.querySelector<HTMLInputElement>('input[type=file]')!
    fireEvent.change(input, { target: { files: [new File(['bad'], 'bad.png')] } })
    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('Invalid image'))
    expect(screen.getByLabelText('Character name')).toBeTruthy()
  })

  it('restores a binned conversation', async () => {
    const root = mount('bin')
    const item = { id: 'v1', title: 'Video chat', kind: 'video' as const, deleted_at: 1 }
    writeVideoConversationBin(document, [item])
    vi.stubGlobal('fetch', vi.fn(async (url: string) => url === '/api/conversations'
      ? reply({ conversations: [] }) : reply({ projects: [] })))
    render(<VideoStudioBin mount={root} />, { container: root })
    expect(screen.getByText('Video chat')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Restore' }))
    await waitFor(() => expect(screen.getByText('The Temporary Bin is empty.')).toBeTruthy())
    expect(window.localStorage.getItem('tara.video.conversation-bin.v1')).toBe('[]')
  })

  it('keeps a binned conversation on delete failure and removes it on retry', async () => {
    const root = mount('bin')
    const confirmation = mount('confirmDialogMount')
    confirmation.addEventListener('tara:confirm-dialog-open', event => {
      const id = (event as CustomEvent<{ id: number }>).detail.id
      confirmation.dispatchEvent(new CustomEvent('tara:confirm-dialog-result', { detail: { id, value: true } }))
    })
    writeVideoConversationBin(document, [{ id: 'v2', title: 'Old video', kind: 'video', deleted_at: 1 }])
    const request = vi.fn().mockResolvedValueOnce(reply({ error: 'Locked' }, false)).mockResolvedValueOnce(reply({}))
    vi.stubGlobal('fetch', request)
    render(<VideoStudioBin mount={root} />, { container: root })
    fireEvent.click(screen.getByRole('button', { name: 'Delete permanently' }))
    await waitFor(() => expect(request).toHaveBeenCalledTimes(1))
    await waitFor(() => expect((screen.getByRole('button', { name: 'Delete permanently' }) as HTMLButtonElement).disabled).toBe(false))
    expect(screen.getByText('Old video')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Delete permanently' }))
    await screen.findByText('The Temporary Bin is empty.')
    expect(request).toHaveBeenCalledTimes(2)
    expect(window.localStorage.getItem('tara.video.conversation-bin.v1')).toBe('[]')
  })

  it('permanently deletes a binned video conversation with Tara’s video-prefixed ID', async () => {
    const root = mount('bin')
    const confirmation = mount('confirmDialogMount')
    confirmation.addEventListener('tara:confirm-dialog-open', event => {
      const id = (event as CustomEvent<{ id: number }>).detail.id
      confirmation.dispatchEvent(new CustomEvent('tara:confirm-dialog-result', { detail: { id, value: true } }))
    })
    const id = 'video_0123456789abcdef0123456789abcdef'
    writeVideoConversationBin(document, [{ id, title: 'Video Project', kind: 'video', deleted_at: 1 }])
    const request = vi.fn().mockResolvedValue(reply({ deleted: true }))
    vi.stubGlobal('fetch', request)
    render(<VideoStudioBin mount={root} />, { container: root })
    fireEvent.click(screen.getByRole('button', { name: 'Delete permanently' }))
    await screen.findByText('The Temporary Bin is empty.')
    expect(request).toHaveBeenCalledWith(`/api/conversations/${id}`, expect.objectContaining({ method: 'DELETE' }))
    expect(window.localStorage.getItem('tara.video.conversation-bin.v1')).toBe('[]')
  })

  it('shows media refresh errors without retaining stale cards', async () => {
    const root = mount('media')
    root.dataset.kind = 'image'
    root.dataset.source = 'uploaded'
    root.dataset.items = JSON.stringify([{ id: 'i', kind: 'image', filename: 'x.png', url: '/x' }])
    vi.stubGlobal('fetch', vi.fn(async () => reply({ error: 'Locked' }, false)))
    render(<VideoMediaGroup mount={root} />, { container: root })
    act(() => document.dispatchEvent(new CustomEvent('tara:open-video-studio', { detail: { view: 'library', section: 'images' } })))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Open image x.png' })).toBeNull())
  })
})
