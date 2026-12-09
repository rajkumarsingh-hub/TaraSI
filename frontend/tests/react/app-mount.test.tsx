import { act, cleanup, render, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import App from '../../src/App'

afterEach(() => { cleanup(); document.body.replaceChildren() })

describe('React compatibility shell', () => {
  it('mounts the Video Studio panes and sidebar into its same-origin legacy frame', async () => {
    const { container } = render(<App />)
    const frame = container.querySelector('iframe')!
    const doc = frame.contentDocument!
    doc.open()
    doc.write(`<!doctype html><html><body>
      <div id="connection"></div><div id="videoSidebarContent"></div>
      <nav class="video-tabs" role="tablist" data-active-pane="create"></nav>
      <section id="videoCreatePanel"></section><section id="videoUpdatedPromptPanel"></section>
      <section id="videoProjectsPanel"></section><section id="videoSetupPanel"></section>
      <section id="studioLibraryPanel"></section><section id="studioImagesContent" hidden></section>
      <section id="studioVideosContent" hidden></section><section id="studioCharactersContent" hidden></section>
      <section id="studioBinContent" hidden></section>
    </body></html>`)
    doc.close()
    Object.defineProperty(doc.defaultView, 'matchMedia', { configurable: true, value: () => ({ matches: false }) })
    Object.defineProperty(doc.defaultView!.HTMLElement.prototype, 'scrollTo', { configurable: true, value() {} })
    await act(async () => frame.dispatchEvent(new Event('load')))
    await waitFor(() => expect(doc.querySelector('#videoCreateTab[role="tab"]')).not.toBeNull())
    await waitFor(() => expect(doc.querySelector('#studioSidebarImages')?.textContent).toBe('Images'))
    await waitFor(() => expect(doc.querySelector('#studioSidebarVideos')?.textContent).toBe('Videos'))
    expect(doc.querySelector('#studioSidebarCharacters')?.textContent).toBe('Characters')
    const images = doc.getElementById('studioSidebarImages')!
    act(() => images.dispatchEvent(new doc.defaultView!.MouseEvent('click', { bubbles: true })))
    expect(doc.getElementById('studioImagesContent')?.hidden).toBe(false)
    expect(images.getAttribute('aria-current')).toBe('page')
    const tabs = doc.querySelector('.video-tabs')!
    act(() => {
      tabs.dataset.activePane = 'library'
      tabs.dispatchEvent(new doc.defaultView!.CustomEvent('tara:video-pane-state', { detail: { pane: 'library' } }))
    })
    await waitFor(() => expect(doc.getElementById('studioLibraryPanel')?.hidden).toBe(false))
    expect(doc.getElementById('videoCreatePanel')?.hidden).toBe(true)
  })
})
