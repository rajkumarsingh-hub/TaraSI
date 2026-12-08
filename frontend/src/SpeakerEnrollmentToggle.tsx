import { useEffect, useState } from 'react'

export default function SpeakerEnrollmentToggle({ mount, flow }: { mount: HTMLElement; flow: HTMLElement }) {
  const [label, setLabel] = useState(mount.dataset.label || '＋ Start voice enrollment')
  useEffect(() => {
    const syncFlow = (event: Event) => flow.classList.toggle('hidden', !(event as CustomEvent<{ open?: boolean }>).detail?.open)
    mount.addEventListener('tara:voice-enrollment-flow-state', syncFlow)
    return () => mount.removeEventListener('tara:voice-enrollment-flow-state', syncFlow)
  }, [flow, mount])
  useEffect(() => {
    const sync = (event: Event) => {
      const next = (event as CustomEvent<{ label?: string }>).detail?.label
      if (typeof next === 'string') setLabel(next)
    }
    mount.addEventListener('tara:voice-enrollment-toggle-state', sync)
    return () => mount.removeEventListener('tara:voice-enrollment-toggle-state', sync)
  }, [mount])
  const toggle = () => {
    const EventInFrame = mount.ownerDocument.defaultView?.CustomEvent
    if (EventInFrame) mount.dispatchEvent(new EventInFrame('tara:voice-enrollment-toggle'))
  }
  return <button className="profile-start-button" id="startEnrollmentButton" type="button" onClick={toggle}>{label}</button>
}
