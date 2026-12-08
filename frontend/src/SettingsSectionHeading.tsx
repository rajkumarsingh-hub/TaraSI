export default function SettingsSectionHeading({ mount }: { mount: HTMLElement }) {
  const tag = mount.dataset.headingTag === 'h2' ? 'h2' : mount.dataset.headingTag === 'h4' ? 'h4' : 'h3'
  const title = mount.dataset.title
  const titleStyle = tag === 'h2'
    ? { margin: '4px 0 5px', letterSpacing: '-.03em' }
    : mount.dataset.titleMarginTop ? { marginTop: mount.dataset.titleMarginTop } : undefined
  return <>
    {title && (tag === 'h2'
      ? <h2 style={titleStyle}>{title}</h2>
      : tag === 'h4'
        ? <h4>{title}</h4>
      : <h3 id={mount.dataset.titleId} style={titleStyle}>{title}</h3>)}
    {mount.dataset.description && <p className={mount.dataset.descriptionClass || 'settings-note'}>{mount.dataset.description}</p>}
  </>
}
