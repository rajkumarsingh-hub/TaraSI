import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type Props = { button: HTMLButtonElement; initialWorking: boolean }

export default function SendButtonContent({ button, initialWorking }: Props) {
  const [working, setWorking] = useState(initialWorking)

  useEffect(() => {
    const update = (event: Event) => {
      const isWorking = (event as CustomEvent<{ working?: boolean }>).detail?.working
      if (typeof isWorking === 'boolean') setWorking(isWorking)
    }
    button.addEventListener('tara:send-icon', update)
    return () => button.removeEventListener('tara:send-icon', update)
  }, [button])

  useEffect(() => {
    const updateDisabled = (event: Event) => {
      const detail = (event as CustomEvent<{ disabled?: boolean; title?: string }>).detail
      if (typeof detail?.disabled !== 'boolean') return
      button.disabled = detail.disabled
      const title = detail.title || (working ? 'Stop current work' : 'Send message')
      button.title = title
      button.setAttribute('aria-label', title)
    }
    button.addEventListener('tara:send-disabled', updateDisabled)
    return () => button.removeEventListener('tara:send-disabled', updateDisabled)
  }, [button, working])

  useEffect(() => {
    button.title = working ? 'Stop current work' : 'Send message'
    button.setAttribute('aria-label', working ? 'Stop current work' : 'Send message')
    button.classList.toggle('is-stop', working)
  }, [button, working])

  useEffect(() => {
    const stop = (event: MouseEvent) => {
      if (!working) return
      event.preventDefault()
      event.stopPropagation()
      dispatchBridgeEvent(button, 'tara:cancel-current-work')
    }
    button.addEventListener('click', stop)
    return () => button.removeEventListener('click', stop)
  }, [button, working])

  return working
    ? <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2" /></svg>
    : <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M2.01 21 23 12 2.01 3 2 10l15 2-15 2z" />
    </svg>
}
