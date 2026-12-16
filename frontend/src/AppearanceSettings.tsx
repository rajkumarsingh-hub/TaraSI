import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type Theme = 'light' | 'dark' | 'system'
const options: { value: Theme; label: string }[] = [
  { value: 'light', label: 'Light' }, { value: 'dark', label: 'Dark' }, { value: 'system', label: 'System' },
]

function applyDocumentTheme(document: Document, selected: Theme) {
  const effective = selected === 'system'
    ? (document.defaultView?.matchMedia('(prefers-color-scheme: dark)').matches ? 'system-dark' : 'system')
    : selected
  document.documentElement.dataset.theme = effective
  document.querySelector('meta[name="color-scheme"]')?.setAttribute('content', effective.endsWith('dark') ? 'dark' : 'light')
}

export default function AppearanceSettings({ mount }: { mount: HTMLElement }) {
  const initialTheme = options.some((option) => option.value === mount.dataset.theme) ? mount.dataset.theme as Theme : 'system'
  const [theme, setTheme] = useState<Theme>(initialTheme)
  const [saving, setSaving] = useState(mount.dataset.themeSaving === 'true')

  useEffect(() => {
    const document = mount.ownerDocument
    const select = mount.querySelector<HTMLSelectElement>('#themeSelect')
    const sync = (event: Event) => {
      const detail = (event as CustomEvent<{ theme?: string; saving?: boolean }>).detail
      if (options.some((option) => option.value === detail?.theme)) {
        const nextTheme = detail?.theme as Theme
        setTheme(nextTheme)
        applyDocumentTheme(document, nextTheme)
      }
      if (typeof detail?.saving === 'boolean') setSaving(detail.saving)
    }
    applyDocumentTheme(document, theme)
    select?.addEventListener('tara:theme-state', sync)
    const media = document.defaultView?.matchMedia('(prefers-color-scheme: dark)')
    const syncSystemTheme = () => { if (theme === 'system') applyDocumentTheme(document, 'system') }
    media?.addEventListener('change', syncSystemTheme)
    return () => {
      select?.removeEventListener('tara:theme-state', sync)
      media?.removeEventListener('change', syncSystemTheme)
    }
  }, [mount, theme])

  const requestTheme = async (nextTheme: Theme) => {
    const previousTheme = theme
    setTheme(nextTheme)
    setSaving(true)
    try {
      const response = await fetch('/api/preferences', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ theme: nextTheme }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not save the appearance setting.')
      const savedTheme = options.some((option) => option.value === result.theme) ? result.theme as Theme : nextTheme
      setTheme(savedTheme)
      applyDocumentTheme(mount.ownerDocument, savedTheme)
    } catch (error) {
      setTheme(previousTheme)
      applyDocumentTheme(mount.ownerDocument, previousTheme)
      const message = error instanceof Error ? error.message : 'Could not save the appearance setting.'
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message })
    } finally {
      setSaving(false)
    }
  }

  return <>
    <p className="settings-note">Choose a visual theme. System follows your Mac’s appearance setting.</p>
    <div className="theme-choice-grid" role="group" aria-label="Visual theme">
      {options.map((option) => <button
        key={option.value}
        type="button"
        className={`theme-choice theme-choice-${option.value}${theme === option.value ? ' selected' : ''}`}
        aria-pressed={theme === option.value}
        disabled={saving}
        onClick={() => void requestTheme(option.value)}
      >
        <span className="theme-preview" aria-hidden="true">
          <span className="theme-preview-rail" />
          <span className="theme-preview-content"><span /><span /><span /></span>
        </span>
        <strong>{option.label}</strong>
        <span className="theme-choice-description">{option.value === 'system' ? 'Match Mac appearance' : `${option.label} colors`}</span>
      </button>)}
    </div>
    <select className="visually-hidden" id="themeSelect" aria-label="Theme" value={theme} disabled={saving} onChange={(event) => void requestTheme(event.target.value as Theme)} tabIndex={-1} aria-hidden="true">
      {options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
    </select>
  </>
}
