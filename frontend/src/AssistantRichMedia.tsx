import { useEffect, useRef, useState } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type Props = { doc: Document } & (
  | { type: 'artifact'; token: string; kind: string; name: string }
  | { type: 'image'; url: string; name: string }
  | { type: 'downloaded'; kind: string; path: string }
)

export default function AssistantRichMedia(props: Props) {
  const image = useRef<HTMLImageElement>(null)
  const [savedPath, setSavedPath] = useState('')
  useEffect(() => {
    if (props.type !== 'artifact') return
    const onDownloaded = (event: Event) => {
      const detail = (event as CustomEvent<{token?: string; path?: string}>).detail
      if (detail?.token === props.token && detail.path) setSavedPath(detail.path)
    }
    props.doc.addEventListener('tara:artifact-downloaded', onDownloaded)
    return () => props.doc.removeEventListener('tara:artifact-downloaded', onDownloaded)
  }, [props.doc, props.type === 'artifact' ? props.token : ''])
  const openArtifact = () => {
    if (props.type === 'artifact') openArtifactViewer(props.doc, props.token, props.kind, props.name)
    else if (props.type === 'image' && image.current) {
      if (image.current.src.startsWith('data:image/svg+xml;base64,')) openInlineChartImage(props.doc, image.current)
      else dispatchBridgeEvent(props.doc, 'tara:media-lightbox-open', { content: image.current.cloneNode(true) })
    }
  }

  if (props.type === 'downloaded' || (props.type === 'artifact' && savedPath)) {
    const kind = props.kind
    const path = props.type === 'downloaded' ? props.path : savedPath
    return <span className="downloaded-artifact">
    {kind[0]?.toUpperCase()}{kind.slice(1)} downloaded at: <a href="#" title="Open file location" onClick={event => {
      event.preventDefault()
      void fetch('/api/open-location', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ path }) }).then(async response => {
        const result = await response.json()
        if (!response.ok) throw new Error(result.error || 'Could not open file location.')
      }).catch(error => dispatchBridgeEvent(props.doc.getElementById('toast') || props.doc.body, 'tara:toast-show', { message: error instanceof Error ? error.message : String(error) }))
    }}>{path}</a>
  </span>}

  if (props.type === 'image') return <img ref={image} src={props.url} alt={props.name} loading="lazy" className="rich-media" onClick={openArtifact} />

  if (props.kind === 'image') return <img ref={image} src={`/api/artifacts/${props.token}`} alt={props.name} loading="lazy" className="rich-media" data-artifact-token={props.token} onClick={openArtifact} />
  const icon = props.kind === 'audio' ? '♫' : props.kind === 'video' ? '▶' : '▤'
  return <button type="button" className="rich-media artifact-thumb" data-artifact-token={props.token} title={`Open ${props.name}`} aria-label={`Open ${props.kind}: ${props.name}`} onClick={openArtifact}>
    <span className="artifact-icon">{icon}</span><span className="artifact-name">{props.name}</span>
  </button>
}

async function openInlineChartImage(doc: Document, image: HTMLImageElement) {
  const viewer = doc.createElement('div'); viewer.className = 'chart-viewer'; viewer.append(image.cloneNode(true))
  const download = doc.createElement('button'); download.className = 'chart-download'; download.textContent = 'Preparing download…'; download.disabled = true; download.setAttribute('aria-label', 'Download image')
  download.addEventListener('click', async event => {
    event.stopPropagation()
    if (download.disabled || !download.dataset.url) return
    download.disabled = true; download.textContent = 'Saving…'
    try {
      const response = await fetch(download.dataset.url, { cache: 'no-store' })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Download failed.')
      download.textContent = 'Saved to ' + result.saved_to; download.title = result.saved_to
    } catch (error) { download.textContent = 'Download unavailable'; download.title = error instanceof Error ? error.message : String(error) }
    finally { download.disabled = false }
  })
  viewer.append(download)
  dispatchBridgeEvent(doc, 'tara:media-lightbox-open', { content: viewer })
  try {
    const token = image.alt.match(/tara-inline:([a-f0-9]{32})/i)?.[1]
    const svg = () => new TextDecoder().decode(Uint8Array.from(atob(image.src.split(',')[1] || ''), character => character.charCodeAt(0)))
    let response = token ? await fetch('/api/charts/stage', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token, kind: 'image' }) }) : null
    if (!response || !response.ok) response = await fetch('/api/charts/stage', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ svg: svg(), kind: 'image' }) })
    const result = await response.json()
    if (!response.ok) throw new Error(result.error || 'Could not prepare this image for download.')
    download.dataset.url = result.download_url; download.disabled = false; download.textContent = 'Download image'
  } catch (error) { download.textContent = 'Download unavailable'; download.title = error instanceof Error ? error.message : String(error) }
}

function openArtifactViewer(doc: Document, token: string, kind: string, name: string) {
  const viewer = doc.createElement('div')
  viewer.className = 'chart-viewer'
  const url = `/api/artifacts/${token}`
  let preview: HTMLElement
  if (kind === 'image') {
    const image = doc.createElement('img'); image.src = url; image.alt = name; preview = image
  } else if (kind === 'video' || kind === 'audio') {
    const media = doc.createElement(kind) as HTMLMediaElement
    media.src = url
    if (kind === 'video') (media as HTMLVideoElement).controls = true
    else (media as HTMLAudioElement).controls = true
    media.preload = 'metadata'; preview = media
  } else if (/\.(pdf|txt|md|csv|json|xml|html?)$/i.test(name)) {
    const frame = doc.createElement('iframe'); frame.src = url; frame.title = name; frame.style.cssText = 'width:min(88vw,1000px);height:78vh;border:0;background:#fff'; preview = frame
  } else {
    const card = doc.createElement('div'); card.className = 'artifact-preview-card'; card.textContent = `${name}\n\n${kind === 'file' ? 'File' : `Generated ${kind}`}`; preview = card
  }
  viewer.append(preview)
  const download = doc.createElement('button')
  download.className = 'chart-download'; download.textContent = 'Download'; download.setAttribute('aria-label', `Download ${name}`)
  download.addEventListener('click', async event => {
    event.stopPropagation(); download.disabled = true; download.textContent = 'Saving…'
    try {
      const response = await fetch(`/api/artifacts/download/${token}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Download failed.')
      dispatchBridgeEvent(doc, 'tara:artifact-downloaded', { token, kind, path: result.saved_to })
      const notice = doc.createElement('span'); notice.className = 'downloaded-artifact'
      notice.append(doc.createTextNode(`${kind[0]?.toUpperCase()}${kind.slice(1)} downloaded at: `))
      const link = doc.createElement('a'); link.href = '#'; link.textContent = result.saved_to; link.title = 'Open file location'
      link.addEventListener('click', async click => {
        click.preventDefault()
        const opened = await fetch('/api/open-location', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ path: result.saved_to }) })
        const body = await opened.json()
        if (!opened.ok) dispatchBridgeEvent(doc.getElementById('toast') || doc.body, 'tara:toast-show', { message: body.error || 'Could not open file location.' })
      })
      notice.append(link); preview.replaceWith(notice); download.textContent = 'Downloaded'; download.title = result.saved_to
    } catch (error) {
      download.textContent = 'Download failed'; download.title = error instanceof Error ? error.message : String(error); download.disabled = false
    }
  })
  viewer.append(download)
  dispatchBridgeEvent(doc, 'tara:media-lightbox-open', { content: viewer })
}
