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
  return <>
    {isBin ? <div className="studio-bin-heading"><h2 className="video-section-title">{mount.dataset.title}</h2>
      <button type="button" className="studio-bin-empty-button" disabled={!bin.count || bin.busy}
        onClick={() => mount.ownerDocument.dispatchEvent(new CustomEvent('tara:studio-bin-empty-request'))}>
        {bin.busy ? 'Emptying…' : 'Empty bin'}
      </button></div> : <h2 className="video-section-title">{mount.dataset.title || ''}</h2>}
    {mount.dataset.subtitle && <p className="video-section-subtitle">{mount.dataset.subtitle}</p>}
  </>
}
