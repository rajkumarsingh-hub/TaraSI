import { useEffect, useState } from 'react'

type Choice = { value: string; label: string }
export type EnrollmentSelectorState = {
  profiles: Choice[]
  languages: Choice[]
  profileId: string
  language: string
  profileDisabled: boolean
  languageDisabled: boolean
}

type Props = { mount: HTMLElement; initialState: EnrollmentSelectorState }

export default function SpeakerEnrollmentSelectors({ mount, initialState }: Props) {
  const [state, setState] = useState(initialState)
  useEffect(() => {
    const sync = (event: Event) => {
      const next = (event as CustomEvent<EnrollmentSelectorState>).detail
      if (next) setState(next)
    }
    mount.addEventListener('tara:enrollment-selectors-state', sync)
    return () => mount.removeEventListener('tara:enrollment-selectors-state', sync)
  }, [mount])

  const request = (eventName: string, value: string) => {
    const EventInFrame = mount.ownerDocument.defaultView?.CustomEvent
    if (EventInFrame) mount.dispatchEvent(new EventInFrame(eventName, { detail: { value } }))
  }

  return <>
    <label>Speaker profile<select id="enrollmentProfile" aria-label="Speaker profile for enrollment" value={state.profileId} disabled={state.profileDisabled} onChange={(event) => request('tara:enrollment-profile-request', event.currentTarget.value)}>
      {state.profiles.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
    </select></label>
    <label>Enrollment language<select id="enrollmentLanguage" aria-label="Voice enrollment language" value={state.language} disabled={state.languageDisabled} onChange={(event) => request('tara:enrollment-language-request', event.currentTarget.value)}>
      {state.languages.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
    </select></label>
  </>
}
