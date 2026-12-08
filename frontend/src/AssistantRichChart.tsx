import { useRef } from 'react'
import { dispatchBridgeEvent } from './bridgeEvent'

type ChartSpec = { title?: string; values?: unknown[]; labels?: unknown[] }

export default function AssistantRichChart({ spec }: { spec: ChartSpec }) {
  const svg = useRef<SVGSVGElement>(null)
  const values = (spec.values || []).map(Number).filter(Number.isFinite).slice(0, 20)
  if (!values.length) return null
  const max = Math.max(...values, 1)
  const gap = 12
  const chartLeft = 36
  const chartRight = 704
  const chartTop = 28
  const chartBottom = 350
  const slot = (chartRight - chartLeft) / values.length
  const labels = Array.isArray(spec.labels) ? spec.labels : []
  const openChart = async (button: HTMLButtonElement) => {
    if (!svg.current) return
    const doc = button.ownerDocument
    const viewer = doc.createElement('div'); viewer.className = 'chart-viewer'; viewer.append(svg.current.cloneNode(true))
    const download = doc.createElement('button'); download.className = 'chart-download'; download.textContent = 'Preparing download…'; download.disabled = true; download.setAttribute('aria-label', 'Download chart')
    download.addEventListener('click', async event => {
      event.stopPropagation()
      if (download.disabled || !download.dataset.url) return
      download.disabled = true; download.textContent = 'Saving…'
      try {
        const response = await fetch(download.dataset.url, { cache: 'no-store' })
        const result = await response.json()
        if (!response.ok) throw new Error(result.error || 'Download failed.')
        download.textContent = `Saved to ${result.saved_to}`; download.title = result.saved_to
      } catch (error) {
        download.textContent = 'Download unavailable'; download.title = error instanceof Error ? error.message : String(error)
      } finally { download.disabled = false }
    })
    viewer.append(download)
    dispatchBridgeEvent(doc, 'tara:media-lightbox-open', { content: viewer })
    try {
      const response = await fetch('/api/charts/stage', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ svg: svg.current.outerHTML }) })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'Could not prepare this chart for download.')
      download.dataset.url = result.download_url; download.disabled = false; download.textContent = 'Download chart'
    } catch (error) {
      download.textContent = 'Download unavailable'; download.title = error instanceof Error ? error.message : String(error)
    }
  }
  return <>
    <button type="button" className="rich-media" title={spec.title || 'Open chart'} aria-label={`Enlarge chart: ${String(spec.title || 'Chart')}`} onClick={event => {
      event.stopPropagation()
      void openChart(event.currentTarget)
    }}>
      <svg ref={svg} xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 420" width="720" height="420" role="img" aria-label={String(spec.title || 'Chart')}>
        {spec.title && <text x="360" y="18" textAnchor="middle" fontSize="14" fill="currentColor">{spec.title}</text>}
        {values.map((value, index) => {
          const barWidth = Math.max(2, slot - gap)
          const height = value / max * (chartBottom - chartTop)
          return <g key={index}>
            <rect x={chartLeft + index * slot + gap / 2} y={chartBottom - height} width={barWidth} height={height} fill="#2563eb" />
            {labels[index] != null && labels[index] !== '' && <text x={chartLeft + index * slot + slot / 2} y="382" textAnchor="middle" fontSize="11" fill="currentColor">{String(labels[index])}</text>}
          </g>
        })}
      </svg>
    </button>
    {spec.title && <span>{spec.title} </span>}
  </>
}
