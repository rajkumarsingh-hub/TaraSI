export default function VideoStudioSectionHeading({ mount }: { mount: HTMLElement }) {
  if (mount.dataset.headingTag === 'h3') return <h3>{mount.dataset.title || ''}</h3>
  return <>
    <h2 className="video-section-title">{mount.dataset.title || ''}</h2>
    {mount.dataset.subtitle && <p className="video-section-subtitle">{mount.dataset.subtitle}</p>}
  </>
}
