import { useEffect, useState } from 'react'

type RuleCatalog = {
  policy: string
  groups: Array<{ id: string; label: string; rules: Array<{ id: string; instruction: string }> }>
}

function ruleLabel(id: string, group: string) {
  const words = id.replace(new RegExp(`^${group}_`), '').replace(/_/g, ' ')
  return words.replace(/\b\w/g, letter => letter.toUpperCase())
}

export default function VideoRulesSettings({ active }: { active: boolean }) {
  const [catalog, setCatalog] = useState<RuleCatalog | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    if (!active || catalog) return
    let current = true
    setError('')
    void fetch('/api/video/rules?details=1', { cache: 'no-store' }).then(async response => {
      const data = await response.json()
      if (!response.ok || !Array.isArray(data.groups)) throw new Error(data.error || 'Could not load video rules.')
      if (current) setCatalog(data as RuleCatalog)
    }).catch(reason => {
      if (current) setError(reason instanceof Error ? reason.message : 'Could not load video rules.')
    })
    return () => { current = false }
  }, [active, catalog, attempt])

  return <section className="settings-section">
    <h4>Video Rules</h4>
    <p className="settings-note">Read the mandatory rules Tara uses for video planning and generation. These rules are read only.</p>
    {error ? <p role="alert">{error} <button type="button" className="memory-close" onClick={() => setAttempt(value => value + 1)}>Retry</button></p>
      : !catalog ? <p role="status" className="settings-note">Loading video rules…</p>
      : <>
        <p className="settings-note">{catalog.policy}</p>
        {catalog.groups.map(group => <section key={group.id} className="settings-section">
          <h3>{group.label}</h3>
          <p className="settings-note">{group.id === 'common' ? 'Applies to every video.' : `Applies when ${group.label.replace(/ rules$/i, '')} is selected.`}</p>
          <ol>{group.rules.map(rule => <li key={rule.id}><strong>{ruleLabel(rule.id, group.id)}:</strong> {rule.instruction}</li>)}</ol>
        </section>)}
      </>}
  </section>
}
