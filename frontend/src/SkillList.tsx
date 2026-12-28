import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'
import { EmptyState } from './StateViews'

type Skill = { id: string; name: string; description: string; source?: string; enabled: boolean }
type State = { skills: Skill[]; pendingId?: string }
type Props = { mount: HTMLUListElement; initialState: State }

export default function SkillList({ mount, initialState }: Props) {
  const [state, setState] = useState(initialState)

  useEffect(() => {
    const syncState = (event: Event) => {
      const detail = (event as CustomEvent<State>).detail
      if (detail) setState(detail)
    }
    const syncResult = (event: Event) => {
      const detail = (event as CustomEvent<{id:string;enabled:boolean}>).detail
      if (!detail) return
      setState((current) => ({ ...current, pendingId: undefined,
        skills: current.skills.map((skill) => skill.id === detail.id ? { ...skill, enabled: detail.enabled } : skill) }))
    }
    mount.addEventListener('tara:skills-state', syncState)
    mount.addEventListener('tara:skill-toggle-result', syncResult)
    return () => {
      mount.removeEventListener('tara:skills-state', syncState)
      mount.removeEventListener('tara:skill-toggle-result', syncResult)
    }
  }, [mount])

  const requestToggle = async (skill: Skill, enabled: boolean) => {
    setState((current) => ({ ...current, pendingId: skill.id }))
    try {
      const response = await fetch('/api/settings/skill', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: skill.id, enabled }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || `Could not update ${skill.name}.`)
      setState((current) => ({ ...current, pendingId: undefined, skills: current.skills.map((item) => item.id === skill.id ? { ...item, enabled } : item) }))
    } catch (error) {
      setState((current) => ({ ...current, pendingId: undefined }))
      dispatchBridgeEvent(mount.ownerDocument.getElementById('toast') || mount, 'tara:toast-show', {
        message: error instanceof Error ? error.message : `Could not update ${skill.name}.`,
      })
    }
  }

  return <>
    {state.skills.length ? state.skills.map((skill) => <li className="settings-item" key={skill.id}>
      <div className="settings-item-main">
        <div className="settings-item-title">{skill.name}</div>
        <div className="settings-item-desc">{skill.description}</div>
        {skill.source && <div className="settings-item-source">Source: {skill.source}</div>}
      </div>
      <input
        type="checkbox"
        checked={skill.enabled}
        disabled={state.pendingId === skill.id}
        aria-label={`${skill.enabled ? 'Disable' : 'Enable'} skill: ${skill.name}`}
        onChange={(event) => requestToggle(skill, event.currentTarget.checked)}
      />
    </li>) : <EmptyState as="li" className="settings-empty" message="No skills are available." />}
  </>
}
