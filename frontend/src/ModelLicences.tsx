import { useEffect, useState } from 'react'
import { licenceBadge, monetisedOutputWarning, type LicenceEntry } from './modelLicenceData'

type Catalog = { models: LicenceEntry[]; disclaimer?: string }

export default function ModelLicences() {
  const [models, setModels] = useState<LicenceEntry[]>([])
  const [disclaimer, setDisclaimer] = useState('')
  const [source, setSource] = useState('')
  const [licenceName, setLicenceName] = useState('')
  const [licenceUrl, setLicenceUrl] = useState('')
  const [accepted, setAccepted] = useState(false)
  const [confirmUnknown, setConfirmUnknown] = useState(false)
  const [status, setStatus] = useState('')

  const load = async () => {
    try {
      const response = await fetch('/api/models/licences', { cache: 'no-store' })
      const result = (await response.json()) as Catalog
      if (!response.ok) throw new Error('Could not load model licences.')
      setModels(result.models || [])
      setDisclaimer(result.disclaimer || '')
    } catch {
      setStatus('Model licence list could not be loaded.')
    }
  }

  useEffect(() => { void load() }, [])

  const accept = async (entry: LicenceEntry) => {
    const response = await fetch('/api/models/licences/accept', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model_id: entry.id, accepted_terms: true }),
    })
    const result = await response.json()
    setStatus(response.ok ? `${entry.name} licence accepted.` : (result.error || 'Acceptance failed.'))
    if (response.ok) void load()
  }

  const registerByom = async () => {
    const response = await fetch('/api/models/byom', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        source, licence_name: licenceName, licence_url: licenceUrl,
        accepted_terms: accepted, confirm_unknown_licence: confirmUnknown,
      }),
    })
    const result = await response.json()
    setStatus(result.message || result.error || 'Registration failed.')
    if (result.registered) void load()
  }

  return <section aria-label="Model licences">
    <h3>Model licences</h3>
    <p>Default and recommended models are commercial-safe. Conditional or
      non-commercial models need licence acceptance and are never auto-installed.</p>
    {disclaimer ? <p><small>{disclaimer}</small></p> : null}
    <ul>
      {models.map((entry) => {
        const warning = monetisedOutputWarning(entry)
        const needsAcceptance = entry.acceptance?.required && !entry.acceptance?.accepted
        return <li key={entry.id}>
          <strong>{entry.name}</strong> <span>{licenceBadge(entry)}</span>
          {entry.byom ? <span> · Bring your own model</span> : null}
          <div><small>{entry.licence_name}
            {entry.licence_url ? <> · <a href={entry.licence_url} rel="noreferrer" target="_blank">Licence</a></> : null}
          </small></div>
          {warning ? <div role="note"><small>{warning}</small></div> : null}
          {entry.acceptance?.licence_changed
            ? <div><small>Licence changed since acceptance; review and accept again.</small></div> : null}
          {needsAcceptance
            ? <button type="button" onClick={() => void accept(entry)}>Review and accept licence</button>
            : null}
        </li>
      })}
    </ul>
    <h4>Bring your own model</h4>
    <p><small>Add a local model path, URL, or Hugging Face model id. Tara detects
      the licence from local files where present; otherwise declare it from the
      model card. Restricted models are never auto-installed.</small></p>
    <label>Model source <input aria-label="Model source" value={source}
      onChange={(event) => setSource(event.currentTarget.value)} /></label>
    <label>Licence name <input aria-label="Licence name" value={licenceName}
      onChange={(event) => setLicenceName(event.currentTarget.value)} /></label>
    <label>Licence URL <input aria-label="Licence URL" value={licenceUrl}
      onChange={(event) => setLicenceUrl(event.currentTarget.value)} /></label>
    <label><input type="checkbox" checked={confirmUnknown}
      onChange={(event) => setConfirmUnknown(event.currentTarget.checked)} />
      Licence unknown (treated as restricted, non-commercial)</label>
    <label><input type="checkbox" checked={accepted}
      onChange={(event) => setAccepted(event.currentTarget.checked)} />
      I have reviewed the licence notice for this model and accept it</label>
    <button type="button" onClick={() => void registerByom()}>Register model</button>
    {status ? <div role="status" aria-live="polite">{status}</div> : null}
  </section>
}
