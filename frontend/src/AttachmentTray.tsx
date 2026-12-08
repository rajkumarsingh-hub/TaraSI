import { useEffect, useState } from 'react'

type Attachment = { name: string; size: number }
type Props = { mount: HTMLElement; initialFiles: Attachment[] }

function formatFileSize(bytes: number) {
  const size = Number(bytes) || 0
  return size < 1024 ? `${size} B` : size < 1024 * 1024 ? `${(size / 1024).toFixed(1)} KB` : `${(size / 1024 / 1024).toFixed(1)} MB`
}

function AttachmentTray({ mount, initialFiles }: Props) {
  const [files, setFiles] = useState(initialFiles)

  useEffect(() => {
    const update = (event: Event) => {
      const next = (event as CustomEvent<Attachment[]>).detail
      if (Array.isArray(next)) setFiles(next)
    }
    mount.addEventListener('tara:attachment-tray-state', update)
    return () => mount.removeEventListener('tara:attachment-tray-state', update)
  }, [mount])

  const remove = (index: number, file: Attachment) => {
    const EventConstructor = mount.ownerDocument.defaultView?.CustomEvent || CustomEvent
    mount.dispatchEvent(new EventConstructor('tara:attachment-remove', { detail: { index, name: file.name } }))
  }

  return <>
    {files.map((file, index) => <span className="attachment-chip" key={`${file.name}:${file.size}:${index}`}>
      <span className="attachment-chip-name">{file.name} · {formatFileSize(file.size)}</span>
      <button type="button" className="attachment-remove" aria-label={`Remove ${file.name}`} title={`Remove ${file.name}`} onClick={() => remove(index, file)}>×</button>
    </span>)}
  </>
}

export default AttachmentTray
