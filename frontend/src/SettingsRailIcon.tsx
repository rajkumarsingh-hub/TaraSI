import { useEffect, useRef } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

export default function SettingsRailIcon({ svg, parent, mount }: { svg: SVGSVGElement; parent: HTMLElement; mount: HTMLElement }) {
  const host = useRef<HTMLSpanElement>(null)

  useEffect(() => {
    host.current?.replaceChildren(svg)
    return () => { parent.appendChild(svg) }
  }, [svg, parent])

  useEffect(() => {
    const toggle = () => dispatchBridgeEvent(mount.ownerDocument, 'tara:settings-toggle-request')
    mount.addEventListener('click', toggle)
    return () => mount.removeEventListener('click', toggle)
  }, [mount])

  return <span ref={host} style={{ display: 'contents' }} />
}
