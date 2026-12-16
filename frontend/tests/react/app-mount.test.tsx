import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../../src/App'

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const path = String(input)
    if (path === '/api/preferences') return Response.json({ response_mode: 'formal', theme: 'system', user_id: 'test' })
    throw new Error('Offline')
  }))
  HTMLElement.prototype.scrollTo = vi.fn()
  if (!window.matchMedia) vi.stubGlobal('matchMedia', () => ({
    matches: false, addEventListener() {}, removeEventListener() {},
  }))
})

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('React workspace', () => {
  it('renders the workspace and studio navigation without a legacy frame', async () => {
    const { container } = render(<App />)
    expect(container.querySelector('iframe')).toBeNull()
    await waitFor(() => expect(container.querySelector('#studioSidebarImages')?.textContent).toBe('Images'))
    await waitFor(() => expect(container.querySelector('#studioSidebarVideos')?.textContent).toBe('Videos'))
    expect(container.querySelector('#studioSidebarCharacters')?.textContent).toBe('Characters')
    const tabs = container.querySelector('.video-tabs') as HTMLElement
    act(() => {
      tabs.dataset.activePane = 'library'
      tabs.dispatchEvent(new CustomEvent('tara:video-pane-state', { detail: { pane: 'library' } }))
    })
    await waitFor(() => expect((container.querySelector('#studioLibraryPanel') as HTMLElement)?.hidden).toBe(false))
    expect((container.querySelector('#videoCreatePanel') as HTMLElement)?.hidden).toBe(true)
  })

  it('retains the reply style control and opens studio from the utility rail', async () => {
    const { container } = render(<App />)
    await waitFor(() => expect((container.querySelector('#responseMode') as HTMLSelectElement)?.value).toBe('formal'))
    await waitFor(() => expect(container.querySelector('#navVideo svg')).not.toBeNull())
    fireEvent.click(container.querySelector('#navVideo')!)
    await waitFor(() => expect(container.querySelector('#videoDialog')?.classList.contains('hidden')).toBe(false))
    expect(container.querySelector('#videoDialog')?.classList.contains('category-videos-mode')).toBe(true)
  })
})
