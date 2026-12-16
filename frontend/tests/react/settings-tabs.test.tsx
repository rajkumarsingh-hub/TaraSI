import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import SettingsTabs from '../../src/SettingsTabs'

afterEach(() => { cleanup(); document.body.replaceChildren() })

function setup() {
  const nav = document.createElement('nav')
  const title = document.createElement('h1'); title.id = 'workspaceTitle'
  const subtitle = document.createElement('p'); subtitle.id = 'workspaceSubtitle'
  for (const id of ['overview', 'models', 'skills', 'storage', 'tools']) {
    const panel = document.createElement('section'); panel.id = `tab-${id}`; document.body.append(panel)
  }
  const speakerPane = document.createElement('section'); speakerPane.dataset.settingsPane = 'speaker-profiles'; document.body.append(speakerPane)
  const profilesShortcut = document.createElement('button'); profilesShortcut.id = 'openProfilesTab'
  const overviewNav = document.createElement('nav'); overviewNav.id = 'overviewSettingsNav'
  document.body.append(nav, title, subtitle, profilesShortcut, overviewNav)
  return { nav, title, subtitle, profilesShortcut }
}

describe('React Settings navigation', () => {
  it('selects the requested section, updates its panel and announces the workspace title', async () => {
    const { nav, title, subtitle } = setup()
    const titleUpdate = vi.fn(); title.addEventListener('tara:workspace-title', titleUpdate)
    const subtitleUpdate = vi.fn(); subtitle.addEventListener('tara:workspace-subtitle', subtitleUpdate)
    render(<SettingsTabs nav={nav} initialTab="overview" />, { container: nav })
    fireEvent.click(screen.getByRole('tab', { name: 'AI models' }))
    expect(nav.dataset.activeTab).toBe('models')
    expect(document.getElementById('tab-models')?.hidden).toBe(false)
    expect(document.getElementById('tab-overview')?.hidden).toBe(true)
    expect(screen.getByRole('tab', { name: 'AI models' }).getAttribute('aria-selected')).toBe('true')
    const titleEvent = titleUpdate.mock.calls[0]?.[0] as CustomEvent<{ text: string }>
    const subtitleEvent = subtitleUpdate.mock.calls[0]?.[0] as CustomEvent<{ text: string }>
    expect(titleEvent.detail.text).toBe('Settings - AI models')
    expect(subtitleEvent.detail.text).toBe('Browse local AI models and capabilities')
  })

  it('supports arrow-key navigation and opens the speaker-profile overview pane', () => {
    const { nav, profilesShortcut } = setup()
    render(<SettingsTabs nav={nav} initialTab="overview" />, { container: nav })
    fireEvent.keyDown(screen.getByRole('tab', { name: 'Overview' }), { key: 'ArrowRight' })
    expect(nav.dataset.activeTab).toBe('models')
    const opened = vi.fn(); document.getElementById('overviewSettingsNav')!.addEventListener('tara:settings-open-pane', opened)
    fireEvent.click(profilesShortcut)
    expect(nav.dataset.activeTab).toBe('overview')
    expect(opened).toHaveBeenCalledWith(expect.objectContaining({ detail: { pane: 'speaker-profiles' } }))
  })

  it('accepts valid tab-state bridge events and ignores invalid section names', () => {
    const { nav } = setup()
    render(<SettingsTabs nav={nav} initialTab="overview" />, { container: nav })
    act(() => nav.dispatchEvent(new CustomEvent('tara:settings-tab-state', { detail: { tab: 'storage' } })))
    expect(nav.dataset.activeTab).toBe('storage')
    act(() => nav.dispatchEvent(new CustomEvent('tara:settings-tab-state', { detail: { tab: 'missing' } })))
    expect(nav.dataset.activeTab).toBe('storage')
  })
})
