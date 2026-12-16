import { useEffect, useMemo, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type Voice = {
  name: string
  locale: string
  sample?: string
  preview_label?: string
  source?: string
  engine_voice: string
  installed: boolean
}

type VoiceState = { voices: Voice[]; selectedVoice: string }
type Props = { mount: HTMLElement; initialState: VoiceState }

const localeParts = (locale: string) => locale.replaceAll('_', '-').split('-')
const regionNames = new Intl.DisplayNames(['en'], { type: 'region' })
const languageNames = new Intl.DisplayNames(['en'], { type: 'language' })
const regionLabel = (code: string) => regionNames.of(code) || code
const languageLabel = (code: string) => languageNames.of(code) || code
const COUNTRY_PREFERENCE_KEY = 'tara.voice-library.country'

function defaultCountry() {
  try {
    const saved = window.localStorage.getItem(COUNTRY_PREFERENCE_KEY)?.toUpperCase()
    if (saved && /^[A-Z]{2}$/.test(saved)) return saved
    const locale = new Intl.Locale(Intl.DateTimeFormat().resolvedOptions().locale)
    return locale.region || ''
  } catch { return '' }
}

export default function VoiceLibrary({ mount, initialState }: Props) {
  const [state, setState] = useState(initialState)
  const [country, setCountry] = useState(defaultCountry)
  const [language, setLanguage] = useState('')
  const [pending, setPending] = useState('')
  const voices = state.voices || []

  useEffect(() => {
    const syncState = (event: Event) => {
      const detail = (event as CustomEvent<VoiceState>).detail
      if (detail) setState(detail)
    }
    mount.addEventListener('tara:voice-library-state', syncState)
    return () => mount.removeEventListener('tara:voice-library-state', syncState)
  }, [mount])

  const countries = useMemo(() => [...new Set(voices.map((voice) => localeParts(voice.locale)[1]?.toUpperCase() || '')
    .filter((code) => /^[A-Z]{2}$/.test(code)))].sort((a, b) => regionLabel(a).localeCompare(regionLabel(b))), [voices])
  const otherCountries = countries.filter((code) => code !== country)
  const filteredCountries = country ? voices.filter((voice) => localeParts(voice.locale)[1]?.toUpperCase() === country) : voices
  const languages = [...new Set(filteredCountries.map((voice) => localeParts(voice.locale)[0]?.toLowerCase() || '')
    .filter((code) => /^[a-z]{2,3}$/.test(code)))].sort((a, b) => languageLabel(a).localeCompare(languageLabel(b)))
  const visible = voices.filter((voice) => (!country || localeParts(voice.locale)[1]?.toUpperCase() === country)
    && (!language || localeParts(voice.locale)[0]?.toLowerCase() === language))

  const request = async (action: 'preview' | 'select', voice: Voice) => {
    setPending(`${action}:${voice.engine_voice}`)
    try {
      const response = await fetch(action === 'select' ? '/api/voice/select' : '/api/voice/preview', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ voice: voice.engine_voice }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || `Could not ${action} ${voice.name}.`)
      if (action === 'select') {
        const selectedVoice = result.selected_voice || voice.engine_voice
        setState((current) => ({ ...current, selectedVoice }))
        dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: `${voice.name} selected for Tara’s replies.` })
      }
    } catch (error) {
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', { message: error instanceof Error ? error.message : `Could not ${action} ${voice.name}.` })
    } finally {
      setPending('')
    }
  }

  return <>
    <h4>Voice library</h4>
    <p className="settings-note">Filter installed speech voices by country, language, or both.</p>
    <div className="voice-filters">
      <label>Country<select aria-label="Country" value={country} onChange={(event) => {
        const selectedCountry = event.currentTarget.value
        setCountry(selectedCountry)
        setLanguage('')
        try {
          if (selectedCountry) window.localStorage.setItem(COUNTRY_PREFERENCE_KEY, selectedCountry)
          else window.localStorage.removeItem(COUNTRY_PREFERENCE_KEY)
        } catch { /* country selection still applies for this view */ }
      }}>
        <option value="">All countries</option>
        {country && <optgroup label="Your country"><option value={country}>{regionLabel(country)}</option></optgroup>}
        {otherCountries.length > 0 && <optgroup label={country ? 'Other countries' : 'Countries'}>{otherCountries.map((code) => <option key={code} value={code}>{regionLabel(code)}</option>)}</optgroup>}
      </select></label>
      <label>Language<select aria-label="Language" value={language} onChange={(event) => setLanguage(event.currentTarget.value)}>
        <option value="">All languages</option>{languages.map((code) => <option key={code} value={code}>{languageLabel(code)}</option>)}
      </select></label>
    </div>
    <p className="settings-note" aria-live="polite">Showing {visible.length} of {voices.length} voices{country ? ` in ${regionLabel(country)}` : ''}{language ? ` · ${languageLabel(language)}` : ''}.</p>
    <ul className="settings-list voice-library-list">
      {visible.length ? visible.map((voice) => {
        const selected = state.selectedVoice === voice.engine_voice
        return <li className="settings-item" key={voice.engine_voice}>
          <div className="settings-item-main">
            <button type="button" className="settings-item-title voice-preview-title" aria-label={`Play sample for ${voice.name} (${voice.locale})`} disabled={!voice.installed || Boolean(pending)} onClick={() => void request('preview', voice)}>{pending === `preview:${voice.engine_voice}` ? 'Playing…' : `${voice.name} · ${voice.locale}`}</button>
            <div className="settings-item-desc">{voice.preview_label || voice.sample || voice.source}</div>
          </div>
          <div className="voice-actions">
            <button type="button" className={selected ? 'selected' : ''} disabled={selected || !voice.installed || Boolean(pending)} onClick={() => void request('select', voice)}>{pending === `select:${voice.engine_voice}` ? 'Saving…' : selected ? 'Selected' : 'Use voice'}</button>
          </div>
        </li>
      }) : <li className="settings-empty">No voices match these filters.</li>}
    </ul>
  </>
}
