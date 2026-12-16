import { useEffect, useMemo, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type LanguageSettings = { available_languages: string[]; supported_languages: string[]; default_language?: string }
type Props = { mount: HTMLElement }
const names = new Intl.DisplayNames(['en'], { type: 'language' })
const label = (code: string) => names.of(code) || code

export default function VideoLanguages({ mount }: Props) {
  const [settings, setSettings] = useState<LanguageSettings>({ available_languages: [], supported_languages: [] })
  const [loading, setLoading] = useState(true)
  const [pending, setPending] = useState('')
  const [error, setError] = useState('')
  const languages = useMemo(() => [...settings.available_languages].sort((a, b) => label(a).localeCompare(label(b))), [settings.available_languages])

  useEffect(() => {
    let active = true
    void fetch('/api/video/languages', { cache: 'no-store' }).then(async response => {
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not load video languages.')
      if (active) setSettings(result)
    }).catch(reason => { if (active) setError(reason instanceof Error ? reason.message : 'Could not load video languages.') })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [])

  const save = async (code: string, enabled: boolean, makeDefault = false) => {
    if (pending) return
    setPending(code); setError('')
    try {
      const response = await fetch('/api/video/languages', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ language: code, enabled, default: makeDefault }) })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || `Could not update ${label(code)}.`)
      setSettings(result)
      dispatchBridgeEvent(mount.ownerDocument, 'tara:video-languages-changed', result)
    } catch (reason) { setError(reason instanceof Error ? reason.message : `Could not update ${label(code)}.`) }
    finally { setPending('') }
  }

  return <>
    <h4>Video Languages</h4>
    <p className="settings-note">Choose the languages Tara can use for dialogue and narration in videos. Set one as the default for new video projects.</p>
    {!loading && settings.supported_languages.length > 0 && <>
      <h5 className="video-language-section-title">Languages added for videos</h5>
      <div className="video-language-tiles" aria-label="Languages added for videos">
        {settings.supported_languages.map(code => <div className={`video-language-tile${settings.default_language === code ? ' primary' : ''}`} key={code}>
          <button type="button" className="video-language-tile-select" aria-pressed={settings.default_language === code} disabled={Boolean(pending)} onClick={() => void save(code, true, true)}>
            <strong>{label(code)}</strong><small>{settings.default_language === code ? 'Primary language' : 'Set as primary'}</small>
          </button>
          <button type="button" className="video-language-tile-remove" aria-label={`Remove ${label(code)} from video languages`} disabled={Boolean(pending)} onClick={() => void save(code, false)}>×</button>
        </div>)}
      </div>
      <p className="settings-note">Select a tile to make it the primary language. Only one language can be primary at a time.</p>
    </>}
    {loading ? <p className="settings-note">Loading languages…</p> : languages.length ? <ul className="settings-list video-language-list">
      {languages.map(code => {
        const enabled = settings.supported_languages.includes(code)
        return <li className="settings-item" key={code}>
          <div className="settings-item-main"><strong className="settings-item-title">{label(code)}</strong><span className="settings-item-desc">{code.toUpperCase()}</span></div>
          <div className="video-language-actions">
            <button type="button" className={enabled ? 'selected' : ''} aria-pressed={enabled} disabled={Boolean(pending)} onClick={() => void save(code, !enabled)}>{pending === code ? 'Saving…' : enabled ? 'Added for videos' : 'Add for videos'}</button>
          </div>
        </li>
      })}
    </ul> : <p className="settings-note">No languages are available.</p>}
    {error && <p className="video-language-error" role="alert">{error}</p>}
  </>
}
