import { useEffect, useState } from 'react'

export default function VideoStudioSectionHeading({ mount }: { mount: HTMLElement }) {
  const [bin, setBin] = useState({ count: 0, busy: false })
  const isBin = mount.id === 'studioBinHeadingMount'
  useEffect(() => {
    if (!isBin) return
    const doc = mount.ownerDocument
    const update = (event: Event) => setBin((event as CustomEvent<{ count: number; busy: boolean }>).detail)
    doc.addEventListener('tara:studio-bin-state', update)
    doc.dispatchEvent(new CustomEvent('tara:studio-bin-state-request'))
    return () => doc.removeEventListener('tara:studio-bin-state', update)
  }, [mount, isBin])
  if (mount.dataset.headingTag === 'h3') return <h3>{mount.dataset.title || ''}</h3>
  if (!isBin) return null
  return <div className="studio-bin-heading">
    <button type="button" className="studio-bin-empty-button" disabled={!bin.count || bin.busy}
      onClick={() => mount.ownerDocument.dispatchEvent(new CustomEvent('tara:studio-bin-empty-request'))}>
      {bin.busy ? 'Emptying…' : 'Empty Bin'}
    </button>
  </div>
}
