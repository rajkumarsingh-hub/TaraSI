import { useEffect, useState } from 'react'

type Aspect = '9:16' | '1:1' | '16:9'
const frames = new Map<string, Promise<string>>()

function getFrame(kind: 'media' | 'asset', id: string, aspect: Aspect) {
  const key = kind + ':' + id + ':' + aspect
  let request = frames.get(key)
  if (!request) {
    request = fetch('/api/storyboard', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: kind + '_frame', [kind === 'media' ? 'id' : 'key']: id, aspect }),
    }).then(async response => {
      if (!response.ok) throw new Error('Framing unavailable.')
      const result = await response.json()
      return typeof result.position === 'string' ? result.position : '50% 50%'
    }).catch(() => { frames.delete(key); return '50% 50%' })
    frames.set(key, request)
  }
  return request
}

export function useSmartFrame(kind: 'media' | 'asset', id: string, aspect: Aspect, enabled: boolean) {
  const [position, setPosition] = useState('50% 50%')
  useEffect(() => {
    let active = true
    setPosition('50% 50%')
    if (enabled) void getFrame(kind, id, aspect).then(value => { if (active) setPosition(value) })
    return () => { active = false }
  }, [kind, id, aspect, enabled])
  return position
}
