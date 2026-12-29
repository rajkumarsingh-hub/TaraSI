import { cleanup, fireEvent, render, screen, waitFor, act } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import VideoSidebarNav from '../../src/VideoSidebarNav'
import VideoStudioTabs from '../../src/VideoStudioTabs'

afterEach(() => {
  cleanup()
  document.body.replaceChildren()
})

function addPanels() {
  for (const id of [
    'videoCreatePanel', 'videoUpdatedPromptPanel', 'videoProjectsPanel', 'videoSetupPanel',
    'studioLibraryPanel', 'studioImagesContent', 'studioVideosContent', 'studioCharactersContent',
    'studioBinContent', 'videoCharacterDetailsContent', 'videoCharacterFormContent',
  ]) {
    const panel = document.createElement('section')
    panel.id = id
    panel.hidden = true
    document.body.append(panel)
  }
}

describe('Video Studio pane selection', () => {
  it('keeps React on the requested library pane while the old selected tab is still present', async () => {
    addPanels()
    const nav = document.createElement('nav')
    nav.dataset.activePane = 'create'
    document.body.append(nav)
    render(<VideoStudioTabs nav={nav} initialTab="create" />, { container: nav })

    await act(async () => {
      nav.dataset.activePane = 'library'
      nav.dispatchEvent(new CustomEvent('tara:video-pane-state', { detail: { pane: 'library' } }))
    })

    await waitFor(() => {
      expect(document.getElementById('studioLibraryPanel')?.hidden).toBe(false)
      expect(document.getElementById('videoCreatePanel')?.hidden).toBe(true)
      expect(nav.querySelector('[aria-selected="true"]')).toBeNull()
    })
  })

  it('returns from the library to a selected project pane', async () => {
    addPanels()
    const nav = document.createElement('nav')
    nav.dataset.activePane = 'library'
    document.body.append(nav)
    render(<VideoStudioTabs nav={nav} initialTab="library" />, { container: nav })

    await act(async () => {
      nav.dataset.activePane = 'projects'
      nav.dispatchEvent(new CustomEvent('tara:video-pane-state', { detail: { pane: 'projects' } }))
    })

    await waitFor(() => {
      expect(document.getElementById('videoProjectsPanel')?.hidden).toBe(false)
      expect(document.getElementById('studioLibraryPanel')?.hidden).toBe(true)
      expect(nav.querySelector('#videoProjectsTab')?.getAttribute('aria-selected')).toBe('true')
    })
  })

  it('opens each media library with the matching heading and hides stale character screens', async () => {
    addPanels()
    for (const id of ['studioImages', 'studioVideos', 'studioCharacters', 'studioBin']) {
      const panel = document.getElementById(`studio${id.slice('studio'.length)}Content`)
      if (panel) panel.hidden = true
    }
    const mount = document.createElement('div')
    const title = document.createElement('div'); title.id = 'workspaceTitle'; document.body.append(title)
    const subtitle = document.createElement('div'); subtitle.id = 'workspaceSubtitle'; document.body.append(subtitle)
    let titleText = ''
    let subtitleText = ''
    title.addEventListener('tara:workspace-title', event => { titleText = (event as CustomEvent<{ text: string }>).detail.text })
    subtitle.addEventListener('tara:workspace-subtitle', event => { subtitleText = (event as CustomEvent<{ text: string }>).detail.text })
    document.body.append(mount)
    render(<VideoSidebarNav mount={mount} />, { container: mount })

    // Images moved to the separate Image Studio rail; the video sidebar
    // library is Videos / Characters (Bin is on the utility rail).
    expect(screen.queryByRole('button', { name: 'Images' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Videos' }))
    expect(titleText).toBe('Video Studio - Videos')
    expect(subtitleText).toBe('Manage videos in the studio library')

    document.getElementById('videoCharacterDetailsContent')!.hidden = false
    document.getElementById('videoCharacterFormContent')!.hidden = false
    fireEvent.click(screen.getByRole('button', { name: 'Characters' }))

    await waitFor(() => {
      expect(titleText).toBe('Video Studio - Characters')
      expect(subtitleText).toBe('Manage characters in the studio library')
      expect(document.getElementById('studioCharactersContent')?.hidden).toBe(false)
      expect(document.getElementById('videoCharacterDetailsContent')?.hidden).toBe(true)
      expect(document.getElementById('videoCharacterFormContent')?.hidden).toBe(true)
      expect(screen.getByRole('button', { name: 'Characters' }).getAttribute('aria-current')).toBe('page')
    })
  })
})
