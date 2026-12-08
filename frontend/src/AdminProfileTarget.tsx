import { useEffect, useState } from 'react'

type Option = { id: string; label: string }
type State = { options: Option[]; selected: string }
type Props = { mount: HTMLElement; initialState: State }

export default function AdminProfileTarget({ mount, initialState }: Props) {
  const [state, setState] = useState(initialState)
  useEffect(() => {
    const syncState = (event: Event) => {
      const detail = (event as CustomEvent<State>).detail
      if (detail) setState(detail)
    }
    mount.addEventListener('tara:admin-profile-state', syncState)
    return () => mount.removeEventListener('tara:admin-profile-state', syncState)
  }, [mount])

  return <>
    <label>Enrolled profile<select
      id="adminTargetProfile"
      value={state.selected}
      onChange={(event) => setState((current) => ({ ...current, selected: event.currentTarget.value }))}
    >
      {state.options.map((option) => <option key={option.id} value={option.id}>{option.label}</option>)}
    </select></label>
  </>
}
