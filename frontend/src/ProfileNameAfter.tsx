import { useEffect, useState } from 'react'

export type ProfileNameAfterState = {
  showPanel?: boolean
  label: string
  showProfileName: boolean
  showInitialAdmin: boolean
  showAdminPassword: boolean
  explanation: string
}

export default function ProfileNameAfter({ mount, panel, initialState }: { mount: HTMLElement; panel: HTMLElement; initialState: ProfileNameAfterState }) {
  const [state, setState] = useState(initialState)
  useEffect(() => {
    const sync = (event: Event) => {
      const next = (event as CustomEvent<ProfileNameAfterState>).detail
      if (next) setState(next)
    }
    mount.addEventListener('tara:profile-name-after-state', sync)
    return () => mount.removeEventListener('tara:profile-name-after-state', sync)
  }, [mount])

  useEffect(() => { panel.classList.toggle('hidden', !state.showPanel) }, [panel, state.showPanel])

  const save = () => {
    const EventInFrame = mount.ownerDocument.defaultView?.CustomEvent
    if (EventInFrame) mount.dispatchEvent(new EventInFrame('tara:profile-name-save'))
  }

  return <>
    <p className="settings-note">{state.explanation}</p>
    <label id="profileNameWrap" className={state.showProfileName ? '' : 'hidden'}>Profile name<input id="profileNameAfterInput" maxLength={60} placeholder="e.g. Raj - English" autoComplete="off" /></label>
    <label id="saveAdminPasswordWrap" className={state.showAdminPassword ? '' : 'hidden'}>Admin password<input id="saveAdminPassword" type="password" autoComplete="current-password" /></label>
    <div id="saveFirstAdminFields" className={`profile-form${state.showInitialAdmin ? '' : ' hidden'}`}>
      <label>Create admin password<input id="saveInitialPassword" type="password" autoComplete="new-password" minLength={8} /></label>
      <label>Confirm admin password<input id="saveConfirmPassword" type="password" autoComplete="new-password" minLength={8} /></label>
      <p className="settings-note">As the first person enrolled, you will become Tara’s admin.</p>
    </div>
    <button className="profile-start-button" id="saveProfileNameButton" type="button" onClick={save}>{state.label}</button>
  </>
}
