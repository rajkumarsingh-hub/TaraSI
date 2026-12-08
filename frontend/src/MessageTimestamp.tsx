export default function MessageTimestamp({ mount }: { mount: HTMLTimeElement }) {
  const timestamp = Number(mount.dataset.timestamp || 0)
  if (!timestamp) return null
  return <>{new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(timestamp * 1000))}</>
}
