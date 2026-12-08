import { useEffect, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type Attachment = { name: string; size: number; type: string; url: string }

export default function MessageAttachments({ mount }: { mount: HTMLElement }) {
  const [attachments, setAttachments] = useState<Attachment[]>([])
  useEffect(() => {
    const files = (mount as HTMLElement & { _attachmentFiles?: File[] })._attachmentFiles
    if (Array.isArray(files)) {
      const createdUrls: string[] = []
      setAttachments(files.map(file => {
        const url = file.type.startsWith('image/') ? URL.createObjectURL(file) : ''
        if (url) createdUrls.push(url)
        return { name: file.name, size: file.size, type: file.type || '', url }
      }))
      return () => createdUrls.forEach(url => URL.revokeObjectURL(url))
    }
    try {
      const value = JSON.parse(mount.dataset.attachments || '[]')
      setAttachments(Array.isArray(value) ? value.filter(item => item && typeof item.name === 'string') : [])
    } catch { setAttachments([]) }
  }, [mount])

  return <>
    {attachments.map((file, index) => file.type.startsWith('image/') ? <img
      key={`${file.name}-${index}`} className="attached-image-preview" src={file.url} alt={file.name} title={file.name}
      role="button" tabIndex={0} aria-label={`Open image: ${file.name}`}
      onClick={(event) => dispatchBridgeEvent(mount.ownerDocument, 'tara:media-lightbox-open', { content: event.currentTarget.cloneNode(true) })}
      onKeyDown={(event) => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); dispatchBridgeEvent(mount.ownerDocument, 'tara:media-lightbox-open', { content: event.currentTarget.cloneNode(true) }) } }}
    /> : <span key={`${file.name}-${index}`} className="message-attachment" title={`${file.name} · ${formatFileSize(file.size)}`}>📎 {file.name}</span>)}
  </>
}

function formatFileSize(bytes: number) {
  const size = Number(bytes) || 0
  return size < 1024 ? `${size} B` : size < 1024 * 1024 ? `${(size / 1024).toFixed(1)} KB` : `${(size / 1024 / 1024).toFixed(1)} MB`
}
