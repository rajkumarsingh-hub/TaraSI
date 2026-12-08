import { useEffect, useState } from 'react'

const themes = [
  { value: 'light', label: 'Light' },
  { value: 'dark', label: 'Dark' },
  { value: 'system', label: 'System' },
] as const

type Theme = typeof themes[number]['value']
type Props = { mount: HTMLElement; initialTheme: Theme }

export default function ThemeSelect({ mount, initialTheme }: Props) {
  const [theme, setTheme] = useState<Theme>(initialTheme)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    const select = mount.querySelector('select')
    if (!select) return
    const syncTheme = (event: Event) => {
      const detail = (event as CustomEvent<{ theme?: string; saving?: boolean }>).detail
      if (themes.some((item) => item.value === detail?.theme)) setTheme(detail.theme as Theme)
      if (typeof detail?.saving === 'boolean') setSaving(detail.saving)
    }
    select.addEventListener('tara:theme-state', syncTheme)
    return () => select.removeEventListener('tara:theme-state', syncTheme)
  }, [mount])

  const requestTheme = (nextTheme: Theme) => {
    setTheme(nextTheme)
    setSaving(true)
    const select = mount.querySelector('select')
    const CustomEventInFrame = mount.ownerDocument.defaultView?.CustomEvent
    if (select && CustomEventInFrame) {
      select.dispatchEvent(new CustomEventInFrame('tara:theme-request', {
        bubbles: true,
        detail: { theme: nextTheme },
      }))
    }
  }

  return <select
    id="themeSelect"
    aria-label="Theme"
    value={theme}
    disabled={saving}
    onChange={(event) => requestTheme(event.currentTarget.value as Theme)}
  >
    {themes.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
  </select>
}
