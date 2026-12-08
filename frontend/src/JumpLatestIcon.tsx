import { useEffect } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

export default function JumpLatestIcon({ button }: { button: HTMLElement }) {
  useEffect(() => {
    const jump = () => dispatchBridgeEvent(button, 'tara:jump-to-latest')
    button.addEventListener('click', jump)
    return () => button.removeEventListener('click', jump)
  }, [button])

  return <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="m6 9 6 6 6-6" />
  </svg>
}
