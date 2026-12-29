import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { invoke } from '@tauri-apps/api/core'

vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn() }))
import VideoCharacterGallery from '../../src/VideoCharacterGallery'
import VideoCharacterChoices from '../../src/VideoCharacterChoices'
import { VideoCharacterDetails, VideoCharacterEditor } from '../../src/VideoCharacterScreens'
import VideoMediaGroup from '../../src/VideoMediaGroup'
import VideoStudioBin from '../../src/VideoStudioBin'
import MediaLightbox from '../../src/MediaLightbox'

const reply = (value: unknown, ok = true) => ({ ok, json: async () => value })
const media = { id: 'media-1', kind: 'image' as const, filename: 'portrait.png', url: '/media/full', thumbnail_url: '/media/thumb', width: 600, height: 900 }
const character = { id: 'character-1', name: 'Mina', description: 'A curious inventor', video_specs: { aspect_ratio: '9:16', frame_rate: 24, resolution: '320p' } }

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => url.includes('kind=bin') ? reply({ items: [] }) : reply({ uploaded: [media], generated: [] })))
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => window.setTimeout(() => callback(0), 0))
})

afterEach(() => {
  cleanup()
  document.body.replaceChildren()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  delete (window as Window & { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__
})

function useDesktopMediaBridge() {
  Object.defineProperty(window, '__TAURI_INTERNALS__', { configurable: true, value: {} })
  let serial = 0
  const create = vi.spyOn(URL, 'createObjectURL').mockImplementation(() => `blob:tara-${++serial}`)
  const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
  return { create, revoke }
}

function mediaMount(kind: 'image' | 'video', source = 'uploaded') {
  const mount = document.createElement('div')
  mount.id = kind === 'image' ? 'studioImagesUploaded' : 'studioVideosUploaded'
  mount.dataset.kind = kind
  mount.dataset.source = source
  document.body.append(mount)
  return mount
}

describe('React media library', () => {
  it('loads desktop image previews through fetch, lazily opens originals, and revokes URLs on unmount', async () => {
    const { create, revoke } = useDesktopMediaBridge()
    const desktopMedia = { ...media, url: '/api/media/media-1/content', thumbnail_url: '/api/media/media-1/content?thumbnail=1' }
    const requests: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      requests.push(url)
      return new Response(new Blob(['image-bytes'], { type: 'image/png' }), { status: 200 })
    }))
    const mount = mediaMount('image')
    mount.dataset.items = JSON.stringify([desktopMedia])
    const view = render(<VideoMediaGroup mount={mount} />, { container: mount })
    const card = await screen.findByRole('button', { name: 'Open image portrait.png' })
    await waitFor(() => expect(card.querySelector('img')?.getAttribute('src')).toMatch(/^blob:tara-/))
    expect(requests).toContain('/api/media/media-1/content?thumbnail=1')
    expect(requests).not.toContain('/api/media/media-1/content')
    await waitFor(() => expect(create).toHaveBeenCalledTimes(1))
    const opened = vi.fn()
    document.addEventListener('tara:media-lightbox-open', opened)
    fireEvent.click(card)
    await waitFor(() => expect(opened).toHaveBeenCalledOnce())
    expect(requests).toContain('/api/media/media-1/content')
    await waitFor(() => expect(create).toHaveBeenCalledTimes(2))
    expect((opened.mock.calls[0][0] as CustomEvent<{ content: HTMLElement }>).detail.content.querySelector('img')?.getAttribute('src')).toMatch(/^blob:tara-/)
    document.removeEventListener('tara:media-lightbox-open', opened)
    view.unmount()
    expect(revoke).toHaveBeenCalledTimes(2)
  })

  it('loads desktop video thumbnails first and lazily fetches originals when opening playback', async () => {
    useDesktopMediaBridge()
    const clip = { ...media, kind: 'video' as const, filename: 'clip.mp4', url: '/api/media/video-1/content', thumbnail_url: '/api/media/video-1/content?thumbnail=1', aspect_ratio: '9:16' }
    const requests: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      requests.push(url)
      return new Response(new Blob(['video-bytes'], { type: 'video/mp4' }), { status: 200 })
    }))
    const mount = mediaMount('video')
    mount.dataset.items = JSON.stringify([clip])
    render(<VideoMediaGroup mount={mount} />, { container: mount })
    const card = await screen.findByRole('button', { name: 'Open video clip.mp4' })
    await waitFor(() => expect(card.querySelector('img')?.getAttribute('src')).toMatch(/^blob:tara-/))
    await waitFor(() => expect(requests).toContain('/api/media/video-1/content?thumbnail=1'))
    expect(requests).not.toContain('/api/media/video-1/content')
    const opened = vi.fn()
    document.addEventListener('tara:media-lightbox-open', opened)
    fireEvent.click(card)
    await waitFor(() => expect(opened).toHaveBeenCalledOnce())
    expect(requests).toContain('/api/media/video-1/content')
    const detail = (opened.mock.calls[0][0] as CustomEvent<{ content: HTMLElement }>).detail
    expect(detail.content.querySelector('video')?.getAttribute('src')).toMatch(/^blob:tara-/)
    document.removeEventListener('tara:media-lightbox-open', opened)
  })

  it('keeps a desktop video without a thumbnail as a placeholder until opened', async () => {
    useDesktopMediaBridge()
    const clip = { ...media, kind: 'video' as const, filename: 'no-thumb.mp4', url: '/api/media/video-no-thumb/content', thumbnail_url: '', aspect_ratio: '16:9' }
    const requests: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      requests.push(url)
      return new Response(new Blob(['video-bytes'], { type: 'video/mp4' }), { status: 200 })
    }))
    const mount = mediaMount('video')
    mount.dataset.items = JSON.stringify([clip])
    render(<VideoMediaGroup mount={mount} />, { container: mount })
    const card = await screen.findByRole('button', { name: 'Open video no-thumb.mp4' })
    expect(card.querySelector('.studio-video-placeholder')?.textContent).toBe('▶')
    expect(requests).toEqual([])
    const opened = vi.fn()
    document.addEventListener('tara:media-lightbox-open', opened)
    fireEvent.click(card)
    await waitFor(() => expect(opened).toHaveBeenCalledOnce())
    expect(requests).toEqual(['/api/media/video-no-thumb/content'])
    expect((opened.mock.calls[0][0] as CustomEvent<{ content: HTMLElement }>).detail.content.querySelector('video')?.getAttribute('src')).toMatch(/^blob:tara-/)
    document.removeEventListener('tara:media-lightbox-open', opened)
  })

  it('keeps an opened original alive after its card disappears, then revokes on Escape', async () => {
    const { revoke } = useDesktopMediaBridge()
    const desktopMedia = { ...media, url: '/api/media/media-1/content', thumbnail_url: '/api/media/media-1/content?thumbnail=1' }
    vi.stubGlobal('fetch', vi.fn(async () => new Response(new Blob(['image-bytes'], { type: 'image/png' }), { status: 200 })))
    const lightbox = document.createElement('div'); lightbox.id = 'mediaLightboxMount'
    const mount = mediaMount('image')
    mount.dataset.items = JSON.stringify([desktopMedia])
    document.body.append(lightbox)
    render(<MediaLightbox mount={lightbox} />, { container: lightbox })
    render(<VideoMediaGroup mount={mount} />, { container: mount })
    fireEvent.click(await screen.findByRole('button', { name: 'Open image portrait.png' }))
    const dialog = await screen.findByRole('dialog', { name: 'Enlarged media' })
    expect(dialog.querySelector('img')?.getAttribute('src')).toMatch(/^blob:tara-/)

    mount.dispatchEvent(new CustomEvent('tara:studio-media-group-update', { detail: { items: [] } }))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Open image portrait.png' })).toBeNull())
    expect(revoke).toHaveBeenCalledOnce() // The thumbnail URL is released; the lightbox still owns the original.
    fireEvent.keyDown(document, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Enlarged media' })).toBeNull())
    expect(revoke).toHaveBeenCalledTimes(2)
  })

  it('renders uploaded image cards, opens the original, and moves an item to the Bin', async () => {
    let listed = [media]
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      if (url.endsWith('/trash')) { listed = []; return reply({}) }
      return reply({ uploaded: listed, generated: [] })
    }))
    const mount = mediaMount('image')
    mount.dataset.items = JSON.stringify([media])
    const opened = vi.fn()
    document.addEventListener('tara:media-lightbox-open', opened)
    render(<VideoMediaGroup mount={mount} />, { container: mount })
    expect(mount.dataset.items).toBe(JSON.stringify([media]))

    const card = await screen.findByRole('button', { name: 'Open image portrait.png' })
    expect(card.querySelector('img')?.src).toContain('/media/thumb')
    expect(card.parentElement?.className).toContain('studio-media-portrait')
    fireEvent.click(screen.getByLabelText('More actions for portrait.png'))
    expect(screen.getByRole('link', { name: 'Download' }).getAttribute('href')).toBe('/media/full?download=1')
    fireEvent.click(card)
    expect(opened).toHaveBeenCalledOnce()
    const viewer = (opened.mock.calls[0][0] as CustomEvent<{ content: HTMLElement }>).detail.content
    expect(viewer.querySelector('img')?.getAttribute('src')).toBe('/media/full')

    fireEvent.click(screen.getByRole('button', { name: 'Move to Bin' }))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Open image portrait.png' })).toBeNull())
    expect(fetch).toHaveBeenCalledWith('/api/media/media-1/trash', { method: 'POST' })
    document.removeEventListener('tara:media-lightbox-open', opened)
  })

  it('renders video previews with the correct orientation and opens a playable original', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => reply({ uploaded: [{ ...media, kind: 'video', filename: 'clip.mp4', aspect_ratio: '9:16' }], generated: [] })))
    const mount = mediaMount('video')
    mount.dataset.items = JSON.stringify([{ ...media, kind: 'video', filename: 'clip.mp4', aspect_ratio: '9:16' }])
    const opened = vi.fn()
    document.addEventListener('tara:media-lightbox-open', opened)
    render(<VideoMediaGroup mount={mount} />, { container: mount })

    fireEvent.click(await screen.findByRole('button', { name: 'Open video clip.mp4' }))
    const viewer = (opened.mock.calls[0][0] as CustomEvent<{ content: HTMLElement }>).detail.content
    const player = viewer.querySelector('video')
    expect(player?.getAttribute('src')).toBe('/media/full')
    expect(player?.controls).toBe(true)
    expect(player?.playsInline).toBe(true)
    expect(viewer.querySelector('button[aria-label="Close full-size media"]')).not.toBeNull()
    document.removeEventListener('tara:media-lightbox-open', opened)
  })

  it('uploads selected image files, refreshes the group, and clears the picker', async () => {
    const requests: Array<[string, RequestInit | undefined]> = []
    vi.stubGlobal('fetch', vi.fn(async (url: string, options?: RequestInit) => {
      requests.push([url, options])
      if (url === '/api/media/upload') return reply({ media })
      return reply({ uploaded: [media], generated: [] })
    }))
    const mount = mediaMount('image')
    const input = document.createElement('input')
    input.id = 'studioImageUpload'; input.type = 'file'; document.body.append(input)
    render(<VideoMediaGroup mount={mount} />, { container: mount })
    const file = new File(['image'], 'new.png', { type: 'image/png' })
    fireEvent.change(input, { target: { files: [file] } })

    await waitFor(() => expect(requests.some(([url]) => url === '/api/media/upload')).toBe(true))
    expect(input.value).toBe('')
    expect(((requests.find(([url]) => url === '/api/media/upload')?.[1]?.body as FormData).get('file') as File).name).toBe('new.png')
  })

  it('opens the picker and reports upload errors while clearing the selected files', async () => {
    const mount = mediaMount('video')
    const input = document.createElement('input')
    input.id = 'studioVideoUpload'; input.type = 'file'; document.body.append(input)
    const click = vi.spyOn(input, 'click')
    vi.stubGlobal('fetch', vi.fn(async () => reply({ error: 'Unsupported video format.' }, false)))
    const toasted = vi.fn()
    mount.addEventListener('tara:toast-show', toasted)
    render(<VideoMediaGroup mount={mount} />, { container: mount })
    fireEvent.click(screen.getByRole('button', { name: 'Upload a video' }))
    expect(click).toHaveBeenCalledOnce()
    fireEvent.change(input, { target: { files: [new File(['bad'], 'bad.txt', { type: 'text/plain' })] } })
    await waitFor(() => expect(input.value).toBe(''))
    await waitFor(() => expect(toasted).toHaveBeenCalledWith(expect.objectContaining({ detail: { message: 'Unsupported video format.' } })))
    mount.removeEventListener('tara:toast-show', toasted)
  })

  it('loads Uploaded and Generated image groups when the Images menu opens', async () => {
    const generated = { ...media, id: 'generated-1', filename: 'generated.png' }
    vi.stubGlobal('fetch', vi.fn(async () => reply({ uploaded: [media], generated: [generated] })))
    const uploadedMount = mediaMount('image')
    const generatedMount = document.createElement('div'); generatedMount.id = 'studioImagesGenerated'
    generatedMount.dataset.kind = 'image'; generatedMount.dataset.source = 'generated'; document.body.append(generatedMount)
    render(<VideoMediaGroup mount={uploadedMount} />, { container: uploadedMount })
    render(<VideoMediaGroup mount={generatedMount} />, { container: generatedMount })
    await act(async () => { document.dispatchEvent(new CustomEvent('tara:open-video-studio', { detail: { view: 'library', section: 'images' } })) })
    expect(await screen.findByRole('button', { name: 'Open image portrait.png' })).toBeTruthy()
    expect(await screen.findByRole('button', { name: 'Open image generated.png' })).toBeTruthy()
    expect(fetch).toHaveBeenCalledWith('/api/media?kind=image', { cache: 'no-store' })
  })

  it('loads video records only when the Videos menu opens', async () => {
    const clip = { ...media, id: 'video-1', kind: 'video' as const, filename: 'clip.mp4', aspect_ratio: '16:9' }
    vi.stubGlobal('fetch', vi.fn(async () => reply({ uploaded: [clip], generated: [] })))
    const mount = mediaMount('video')
    render(<VideoMediaGroup mount={mount} />, { container: mount })
    await act(async () => { document.dispatchEvent(new CustomEvent('tara:open-video-studio', { detail: { view: 'library', section: 'videos' } })) })
    expect(await screen.findByRole('button', { name: 'Open video clip.mp4' })).toBeTruthy()
    expect(fetch).toHaveBeenCalledWith('/api/media?kind=video', { cache: 'no-store' })
  })

  it('renames through the in-app text prompt and reloads the saved media', async () => {
    const requests: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string) => { requests.push(url); return reply({ uploaded: [media], generated: [] }) }))
    const mount = mediaMount('image')
    mount.dataset.items = JSON.stringify([media])
    const prompt = document.createElement('div'); prompt.id = 'textPromptDialogMount'; document.body.append(prompt)
    prompt.addEventListener('tara:text-prompt-open', (event) => {
      const id = (event as CustomEvent<{ id: number }>).detail.id
      prompt.dispatchEvent(new CustomEvent('tara:text-prompt-result', { detail: { id, value: 'renamed.png' } }))
    })
    render(<VideoMediaGroup mount={mount} />, { container: mount })

    fireEvent.click(await screen.findByRole('button', { name: 'Rename' }))
    await waitFor(() => expect(requests).toContain('/api/media/media-1/rename'))
    expect(requests.filter(url => url === '/api/media?kind=image').length).toBeGreaterThan(0)
  })
})

describe('React character library', () => {
  it('clears stale gallery cards when the character refresh fails', async () => {
    const gallery = document.createElement('div')
    gallery.dataset.characters = JSON.stringify([character])
    const choices = document.createElement('div')
    choices.id = 'videoCharacterChoiceControl'
    document.body.append(gallery, choices)
    vi.stubGlobal('fetch', vi.fn(async () => reply({ error: 'Storage is locked.' }, false)))
    const toasted = vi.fn()
    document.addEventListener('tara:toast-show', toasted)
    render(<VideoCharacterGallery mount={gallery} />, { container: gallery })
    render(<VideoCharacterChoices mount={choices} />, { container: choices })
    expect(await screen.findByRole('button', { name: 'View Mina character details' })).toBeTruthy()

    await act(async () => {
      document.dispatchEvent(new CustomEvent('tara:open-video-studio', { detail: { view: 'library', section: 'characters' } }))
    })
    await waitFor(() => expect(screen.queryByRole('button', { name: 'View Mina character details' })).toBeNull())
    expect(toasted).toHaveBeenCalledOnce()
    document.removeEventListener('tara:toast-show', toasted)
  })

  it('opens character details and the add/edit screens from the card and menu', async () => {
    const mount = document.createElement('div')
    mount.dataset.characters = JSON.stringify([character])
    const detailMount = document.createElement('div'); detailMount.id = 'videoCharacterDetailsMount'
    const editorMount = document.createElement('div'); editorMount.id = 'videoCharacterEditorMount'
    const gallery = document.createElement('section'); gallery.id = 'studioCharactersContent'
    const details = document.createElement('section'); details.id = 'videoCharacterDetailsContent'; details.hidden = true
    const form = document.createElement('section'); form.id = 'videoCharacterFormContent'; form.hidden = true
    document.body.append(mount, detailMount, editorMount, gallery, details, form)
    const display = vi.fn(); detailMount.addEventListener('tara:video-character-display', display)
    const setup = vi.fn(); editorMount.addEventListener('tara:video-character-editor-setup', setup)
    render(<VideoCharacterGallery mount={mount} />, { container: mount })

    fireEvent.click(await screen.findByRole('button', { name: 'View Mina character details' }))
    expect(display).toHaveBeenCalledOnce()
    expect((display.mock.calls[0][0] as CustomEvent<{ character: typeof character }>).detail.character).toEqual(character)
    expect(details.hidden).toBe(false)
    expect(gallery.hidden).toBe(true)

    fireEvent.click(screen.getByLabelText('More actions for Mina'))
    fireEvent.click(await screen.findByRole('button', { name: 'Edit Configuration' }))
    expect(setup).toHaveBeenCalledOnce()
    expect((setup.mock.calls[0][0] as CustomEvent<{ character: typeof character }>).detail.character).toEqual(character)
    expect(form.hidden).toBe(false)
  })

  it('saves a new character configuration and returns to its details', async () => {
    const editor = document.createElement('div'); editor.id = 'videoCharacterEditorMount'
    const detailsMount = document.createElement('div'); detailsMount.id = 'videoCharacterDetailsMount'
    const gallery = document.createElement('section'); gallery.id = 'studioCharactersContent'
    const details = document.createElement('section'); details.id = 'videoCharacterDetailsContent'; details.hidden = true
    const form = document.createElement('section'); form.id = 'videoCharacterFormContent'; form.hidden = false
    document.body.append(editor, detailsMount, gallery, details, form)
    const savedCharacter = { ...character, name: 'Mina', id: 'saved-character' }
    vi.stubGlobal('fetch', vi.fn(async () => reply({ character: savedCharacter })))
    const refresh = vi.fn(); document.addEventListener('tara:video-character-list-refresh-request', refresh)
    render(<VideoCharacterEditor mount={editor} />, { container: editor })

    editor.dispatchEvent(new CustomEvent('tara:video-character-editor-setup', { detail: { character: null } }))
    // New characters use the structured identity fields (Appearance tab);
    // aspect ratio lives under the Video tab; save is "Save character".
    fireEvent.change(screen.getByLabelText('Character name'), { target: { value: 'Mina' } })
    fireEvent.click(screen.getByRole('button', { name: 'Performance' }))
    fireEvent.change(screen.getByLabelText('Personality and expressions'), { target: { value: 'A curious inventor' } })
    fireEvent.click(screen.getByRole('button', { name: 'Video' }))
    fireEvent.change(screen.getByLabelText('Aspect ratio'), { target: { value: '9:16' } })
    fireEvent.submit(screen.getByRole('button', { name: 'Save character' }).closest('form')!)

    await waitFor(() => expect(screen.getByRole('status').textContent).toBe('Character configuration saved.'))
    const [, options] = (fetch as ReturnType<typeof vi.fn>).mock.calls.find(([url, init]) => url === '/api/video/characters' && init?.method === 'POST') as [string, RequestInit]
    const payload = JSON.parse(String(options.body))
    expect(payload).toMatchObject({ name: 'Mina', video_specs: { aspect_ratio: '9:16' } })
    expect(payload.description).toContain('Personality and expressions: A curious inventor')
    expect(payload.identity_fields).toMatchObject({ name: 'Mina', expression: 'A curious inventor' })
    expect(details.hidden).toBe(false)
    expect(gallery.hidden).toBe(true)
    expect(refresh).toHaveBeenCalledOnce()
    document.removeEventListener('tara:video-character-list-refresh-request', refresh)
  })

  it('keeps an existing character editor open after save errors and Cancel returns to details', async () => {
    const editor = document.createElement('div'); editor.id = 'videoCharacterEditorMount'
    const detailsMount = document.createElement('div'); detailsMount.id = 'videoCharacterDetailsMount'
    const gallery = document.createElement('section'); gallery.id = 'studioCharactersContent'
    const details = document.createElement('section'); details.id = 'videoCharacterDetailsContent'; details.hidden = true
    const form = document.createElement('section'); form.id = 'videoCharacterFormContent'; form.hidden = false
    document.body.append(editor, detailsMount, gallery, details, form)
    vi.stubGlobal('fetch', vi.fn(async () => reply({ error: 'Storage is locked.' }, false)))
    const display = vi.fn(); detailsMount.addEventListener('tara:video-character-display', display)
    render(<VideoCharacterEditor mount={editor} />, { container: editor })

    editor.dispatchEvent(new CustomEvent('tara:video-character-editor-setup', { detail: { character } }))
    fireEvent.change(screen.getByLabelText('Character name'), { target: { value: 'Mina Updated' } })
    fireEvent.submit(screen.getByRole('button', { name: 'Save character' }).closest('form')!)
    expect((await screen.findByRole('status')).textContent).toContain('Character was not saved. Storage is locked.')
    expect(form.hidden).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: '← Cancel' }))
    expect(details.hidden).toBe(false)
    expect(display).toHaveBeenCalledOnce()
  })

  it('shows character details and opens the selected configuration for editing', async () => {
    const detailMount = document.createElement('div'); detailMount.id = 'videoCharacterDetailsMount'
    const editor = document.createElement('div'); editor.id = 'videoCharacterEditorMount'
    document.body.append(detailMount, editor)
    const setup = vi.fn(); editor.addEventListener('tara:video-character-editor-setup', setup)
    render(<VideoCharacterDetails mount={detailMount} />, { container: detailMount })
    act(() => detailMount.dispatchEvent(new CustomEvent('tara:video-character-display', { detail: { character } })))
    expect(await screen.findByText('A curious inventor')).toBeTruthy()
    expect(screen.getByText('9:16 · 320p')).toBeTruthy()
    // Editing is inline on the profile now, not a separate editor screen.
    fireEvent.click(screen.getByRole('button', { name: 'Edit Configuration' }))
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeTruthy()
    expect(setup).not.toHaveBeenCalled()
  })

  it('moves a character to the Bin directly and updates the gallery, matching the Python gallery action', async () => {
    const mount = document.createElement('div')
    mount.dataset.characters = JSON.stringify([character])
    document.body.append(mount)
    vi.stubGlobal('fetch', vi.fn(async () => reply({ character })))
    const refresh = vi.fn(); document.addEventListener('tara:video-character-list-refresh-request', refresh)
    render(<VideoCharacterGallery mount={mount} />, { container: mount })

    fireEvent.click(screen.getByLabelText('More actions for Mina'))
    fireEvent.click(await screen.findByRole('button', { name: 'Move to Bin' }))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'View Mina character details' })).toBeNull())
    expect(fetch).toHaveBeenCalledWith('/api/video/characters/trash', expect.objectContaining({ method: 'POST' }))
    expect(document.querySelector('#confirmDialogMount')).toBeNull()
    expect(refresh).toHaveBeenCalledOnce()
    document.removeEventListener('tara:video-character-list-refresh-request', refresh)
  })
})

describe('React Temporary Bin', () => {
  it('loads desktop Bin downloads through the fetch bridge only after click', async () => {
    useDesktopMediaBridge()
    vi.mocked(invoke).mockReset().mockImplementation(async (command) => command === 'begin_media_download' ? { transfer_id: 'transfer-1' } : { saved: true })
    const url = '/api/media/bin-media/content'
    const mount = document.createElement('div')
    mount.dataset.items = JSON.stringify([{ id: 'bin-media', _type: 'Image', kind: 'image', filename: 'stored.png', url, deleted_at: 1 }])
    document.body.append(mount)
    const requests: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (requestUrl: string) => {
      requests.push(requestUrl)
      if (requestUrl.includes('kind=bin')) return reply({ items: [] })
      if (requestUrl.endsWith('/characters/bin')) return reply({ characters: [] })
      return new Response(new Blob(['media-bytes'], { type: 'image/png' }), { status: 200 })
    }))
    render(<VideoStudioBin mount={mount} />, { container: mount })
    const download = await screen.findByRole('button', { name: 'Download' })
    expect(requests).not.toContain(`${url}?download=1`)
    expect(invoke).not.toHaveBeenCalled()
    fireEvent.click(download)
    await waitFor(() => expect(requests).toContain(`${url}?download=1`))
    await waitFor(() => expect(invoke).toHaveBeenCalledWith('finish_media_download', { transferId: 'transfer-1' }))
    expect(invoke).toHaveBeenCalledWith('write_media_download_chunk', expect.objectContaining({ transferId: 'transfer-1' }))
  })

  it('restores and permanently deletes media items through their API actions', async () => {
    const items = [
      { ...media, id: 'restore-me', filename: 'restore.png', _type: 'Image' as const, deleted_at: 1 },
      { ...media, id: 'delete-me', filename: 'delete.png', _type: 'Image' as const, deleted_at: 2 },
    ]
    let remaining = [...items]
    const mount = document.createElement('div'); mount.dataset.items = JSON.stringify(items)
    document.body.append(mount)
    const confirmation = document.createElement('div'); confirmation.id = 'confirmDialogMount'
    confirmation.addEventListener('tara:confirm-dialog-open', (event) => {
      const id = (event as CustomEvent<{ id: number }>).detail.id
      confirmation.dispatchEvent(new CustomEvent('tara:confirm-dialog-result', { detail: { id, value: true } }))
    })
    document.body.append(confirmation)
    const calls: Array<[string, string]> = []
    vi.stubGlobal('fetch', vi.fn(async (url: string, options?: RequestInit) => {
      calls.push([url, options?.method || 'GET'])
      if (url === '/api/media?kind=bin') return reply({ items: remaining })
      if (url === '/api/video/characters/bin') return reply({ characters: [] })
      if (url === '/api/media/restore-me/restore') remaining = remaining.filter(entry => entry.id !== 'restore-me')
      if (url === '/api/media/delete-me') remaining = remaining.filter(entry => entry.id !== 'delete-me')
      return reply({})
    }))
    render(<VideoStudioBin mount={mount} />, { container: mount })
    expect(screen.getAllByRole('link', { name: 'Download' })[0].getAttribute('href')).toBe('/media/full?download=1')

    fireEvent.click(screen.getAllByRole('button', { name: 'Restore' })[0])
    await waitFor(() => expect(calls).toContainEqual(['/api/media/restore-me/restore', 'POST']))
    await screen.findByText('delete.png')
    await waitFor(() => expect(screen.getAllByRole('button', { name: 'Restore' })).toHaveLength(1))
    fireEvent.click(screen.getByRole('button', { name: 'Delete permanently' }))
    await waitFor(() => expect(calls).toContainEqual(['/api/media/delete-me', 'DELETE']))
    expect(await screen.findByText('The Temporary Bin is empty.')).toBeTruthy()
  })

  it('restores a character with its ID and refreshes the Bin after the operation', async () => {
    const deleted = { ...character, _type: 'Character' as const, deleted_at: 2 }
    const mount = document.createElement('div'); mount.dataset.items = JSON.stringify([deleted]); document.body.append(mount)
    const calls: Array<[string, RequestInit | undefined]> = []
    vi.stubGlobal('fetch', vi.fn(async (url: string, options?: RequestInit) => {
      calls.push([url, options])
      if (url === '/api/video/characters/restore') return reply({ character })
      return reply({})
    }))
    const refreshed = vi.fn(); document.addEventListener('tara:studio-bin-refresh-request', refreshed)
    render(<VideoStudioBin mount={mount} />, { container: mount })
    expect(await screen.findByText('Mina')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Restore' }))
    await waitFor(() => expect(screen.getByText('The Temporary Bin is empty.')).toBeTruthy())
    expect(calls[0][0]).toBe('/api/video/characters/restore')
    expect(calls[0][1]?.method).toBe('POST')
    expect(JSON.parse(String(calls[0][1]?.body))).toEqual({ id: 'character-1' })
    expect(refreshed).toHaveBeenCalledOnce()
    document.removeEventListener('tara:studio-bin-refresh-request', refreshed)
  })
})
