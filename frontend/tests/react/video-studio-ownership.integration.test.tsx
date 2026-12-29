import { createRequire } from 'node:module'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import VideoCharacterChoices from '../../src/VideoCharacterChoices'
import VideoCharacterGallery from '../../src/VideoCharacterGallery'
import MediaLightbox from '../../src/MediaLightbox'
import VideoMediaGroup from '../../src/VideoMediaGroup'
import VideoStudioBin from '../../src/VideoStudioBin'

const require = createRequire(import.meta.url)
const createStudioLibrary = require('../../../tara/web/studio-library.js') as (options: {
  document: Document
  fetch: typeof fetch
  notify?: (message: string) => void
  confirmImpl?: (...args: unknown[]) => boolean
  promptImpl?: (...args: unknown[]) => string | null
}) => { bind: () => void }

const response = (body: unknown) => ({ ok: true, json: async () => body })

afterEach(() => {
  cleanup()
  document.body.replaceChildren()
  vi.unstubAllGlobals()
})

function ownStudioWithReact() {
  const sidebar = document.createElement('div')
  sidebar.id = 'videoSidebarContent'
  sidebar.dataset.reactSidebar = 'true'
  document.body.append(sidebar)

  const legacyFetch = vi.fn(async () => response({ uploaded: [], generated: [], items: [], characters: [] }))
  const library = createStudioLibrary({ document, fetch: legacyFetch as unknown as typeof fetch })
  library.bind()
  return { legacyFetch }
}

describe('React and legacy Video Studio ownership bridge', () => {
  it.each([
    { kind: 'image' as const, section: 'images', name: 'cover.png', item: { id: 'image-1', kind: 'image' as const, filename: 'cover.png', url: '/media/image-1', thumbnail_url: '/thumb/image-1', width: 640, height: 480 } },
    { kind: 'video' as const, section: 'videos', name: 'clip.mp4', item: { id: 'video-1', kind: 'video' as const, filename: 'clip.mp4', url: '/media/video-1', aspect_ratio: '9:16' } },
  ])('$section uses one React fetch/render path when the legacy library is also bound', async ({ kind, section, name, item }) => {
    const { legacyFetch } = ownStudioWithReact()
    const generated = { ...item, id: `${item.id}-generated`, filename: `generated-${name}` }
    const reactFetch = vi.fn(async () => response({ uploaded: [item], generated: [generated] }))
    vi.stubGlobal('fetch', reactFetch)

    const uploadedMount = document.createElement('div')
    uploadedMount.id = kind === 'image' ? 'studioImagesUploaded' : 'studioVideosUploaded'
    uploadedMount.dataset.kind = kind
    uploadedMount.dataset.source = 'uploaded'
    document.body.append(uploadedMount)
    const generatedMount = document.createElement('div')
    generatedMount.id = kind === 'image' ? 'studioImagesGenerated' : 'studioVideosGenerated'
    generatedMount.dataset.kind = kind
    generatedMount.dataset.source = 'generated'
    document.body.append(generatedMount)
    render(<VideoMediaGroup mount={uploadedMount} />, { container: uploadedMount })
    render(<VideoMediaGroup mount={generatedMount} />, { container: generatedMount })

    await act(async () => {
      document.dispatchEvent(new CustomEvent('tara:open-video-studio', { detail: { view: 'library', section } }))
    })

    expect(await screen.findByRole('button', { name: `Open ${kind} ${name}` })).toBeTruthy()
    expect(await screen.findByRole('button', { name: `Open ${kind} generated-${name}` })).toBeTruthy()
    expect(reactFetch).toHaveBeenCalledTimes(1)
    expect(reactFetch).toHaveBeenCalledWith(`/api/media?kind=${kind}`, { cache: 'no-store' })
    expect(legacyFetch).not.toHaveBeenCalled()
  })

  it('loads the Bin once through React while the legacy library is bound', async () => {
    const { legacyFetch } = ownStudioWithReact()
    const reactFetch = vi.fn(async (url: string) => {
      if (url === '/api/media?kind=bin') return response({ items: [{ id: 'bin-image', kind: 'image', filename: 'saved.png', url: '/media/saved.png', deleted_at: 1 }] })
      if (url === '/api/video/characters/bin') return response({ characters: [{ id: 'bin-character', name: 'Mina', deleted_at: 2 }] })
      return response({})
    })
    vi.stubGlobal('fetch', reactFetch)
    const mount = document.createElement('div')
    mount.id = 'studioBinItems'
    document.body.append(mount)
    render(<VideoStudioBin mount={mount} />, { container: mount })

    await act(async () => {
      document.dispatchEvent(new CustomEvent('tara:open-video-studio', { detail: { view: 'library', section: 'bin' } }))
    })

    expect(await screen.findByText('saved.png')).toBeTruthy()
    expect(await screen.findByText('Mina')).toBeTruthy()
    expect(reactFetch.mock.calls.map(([url]) => url).sort()).toEqual(['/api/media?kind=bin', '/api/storyboard', '/api/video/characters/bin'])
    expect(legacyFetch).not.toHaveBeenCalled()
  })

  it('loads Characters once through React and shares the result with the gallery', async () => {
    const { legacyFetch } = ownStudioWithReact()
    const controller = { showCharacterGallery: vi.fn() }
    vi.stubGlobal('videoProjectController', controller)
    const character = { id: 'character-1', name: 'Mina', description: 'A curious inventor', video_specs: { aspect_ratio: '9:16', frame_rate: '30', resolution: '448p' } }
    const reactFetch = vi.fn(async () => response({ characters: [character] }))
    vi.stubGlobal('fetch', reactFetch)

    const choiceMount = document.createElement('div')
    choiceMount.id = 'videoCharacterChoiceControl'
    choiceMount.dataset.reactVideoCharacterChoices = 'true'
    const galleryMount = document.createElement('div')
    galleryMount.id = 'videoCharacterList'
    galleryMount.dataset.characters = '[]'
    document.body.append(choiceMount, galleryMount)
    render(<VideoCharacterChoices mount={choiceMount} />, { container: choiceMount })
    render(<VideoCharacterGallery mount={galleryMount} />, { container: galleryMount })

    await act(async () => {
      document.dispatchEvent(new CustomEvent('tara:open-video-studio', { detail: { view: 'library', section: 'characters' } }))
    })

    expect(await screen.findByRole('button', { name: 'View Mina character details' })).toBeTruthy()
    expect(await screen.findByRole('option', { name: 'Mina' })).toBeTruthy()
    expect(reactFetch).toHaveBeenCalledTimes(1)
    expect(reactFetch).toHaveBeenCalledWith('/api/video/characters', { cache: 'no-store' })
    expect(legacyFetch).not.toHaveBeenCalled()
    expect(controller.showCharacterGallery).not.toHaveBeenCalled()
  })

  it('opens and closes the React lightbox through the media bridge', async () => {
    const { legacyFetch } = ownStudioWithReact()
    const item = { id: 'image-1', kind: 'image' as const, filename: 'cover.png', url: '/media/cover.png', thumbnail_url: '/thumb/cover.png', width: 400, height: 600 }
    vi.stubGlobal('fetch', vi.fn(async () => response({ uploaded: [item], generated: [] })))
    const lightboxMount = document.createElement('div')
    lightboxMount.id = 'mediaLightboxMount'
    const mediaMount = document.createElement('div')
    mediaMount.id = 'studioImagesUploaded'
    mediaMount.dataset.kind = 'image'
    mediaMount.dataset.source = 'uploaded'
    document.body.append(lightboxMount, mediaMount)
    render(<MediaLightbox mount={lightboxMount} />, { container: lightboxMount })
    render(<VideoMediaGroup mount={mediaMount} />, { container: mediaMount })

    await act(async () => {
      document.dispatchEvent(new CustomEvent('tara:open-video-studio', { detail: { view: 'library', section: 'images' } }))
    })
    fireEvent.click(await screen.findByRole('button', { name: 'Open image cover.png' }))

    const dialog = await screen.findByRole('dialog', { name: 'Enlarged media' })
    expect(dialog.querySelector('img')?.getAttribute('src')).toBe('/media/cover.png')
    fireEvent.click(screen.getByRole('button', { name: 'Close full-size media' }))
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Enlarged media' })).toBeNull())
    expect(legacyFetch).not.toHaveBeenCalled()
  })
})
